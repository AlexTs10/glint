# /// script
# requires-python = ">=3.12"
# dependencies = ["modal==1.5.1", "aiohttp>=3.12,<4"]
# ///
"""Issue a short-lived connection to the signed client over its private pipe."""

import argparse
import asyncio
import json
import os
import signal
import sys
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import modal
from aiohttp import ClientError, ClientSession, ClientTimeout

ENVIRONMENT = os.environ.get("MODAL_ENVIRONMENT", "main")
VERSION = "neo-drive/1"


@asynccontextmanager
async def proxy_token():
    tokens = modal.Workspace.from_context().proxy_tokens
    token = await tokens.create.aio()
    try:
        existing = await tokens.list.aio(environment_name=ENVIRONMENT)
        if not any(t.token_id == token.token_id for t in existing):
            await tokens.allow.aio(token.token_id, ENVIRONMENT)
        yield {"Modal-Key": token.token_id, "Modal-Secret": token.token_secret}
    finally:
        await tokens.delete.aio(token.token_id)


async def ready(client, remote, auth):
    started = time.monotonic()
    for attempt in range(240):
        try:
            async with client.get(
                remote + "/health", headers=auth, allow_redirects=False, timeout=ClientTimeout(total=12)
            ) as r:
                if r.status == 200:
                    info = await r.json()
                    if not (
                        info.get("ready")
                        and info.get("protocol") == VERSION
                        and info.get("architecture") == "Skydive-Neo-OSS"
                        and info.get("tp_size") == 2
                    ):
                        raise RuntimeError("Unexpected Neo health response")
                    if info.get("busy"):
                        raise RuntimeError("Another Neo session is active")
                    print(f"Ready in {time.monotonic() - started:.1f}s", file=sys.stderr)
                    return
                if r.status not in (502, 503, 504) and not (r.status in (401, 403) and attempt < 3):
                    raise RuntimeError(f"Modal health request failed (HTTP {r.status})")
        except (ClientError, TimeoutError):
            pass
        await asyncio.sleep(5)
    raise TimeoutError("Neo did not become ready")


async def connect(grant):
    if grant and (sys.stdout.isatty() or sys.stdin.isatty()):
        raise RuntimeError("Start Drive from the signed app")
    workspace = modal.Workspace.from_context()
    await workspace.hydrate.aio()
    print(f"Starting two H100s in {workspace.name}/{ENVIRONMENT}", file=sys.stderr)
    server = modal.Function.from_name("glint-neo-drive", "drive", environment_name=ENVIRONMENT)
    remote = (await server.get_web_url.aio() or "").rstrip("/")
    url = urlparse(remote)
    if url.scheme != "https" or not (url.hostname or "").endswith(".modal.run"):
        raise RuntimeError("Missing authenticated Drive endpoint")
    async with ClientSession() as client, proxy_token() as auth:
        async with asyncio.timeout(1200):
            await ready(client, remote, auth)
        endpoint = "wss://" + url.netloc + "/v1/drive"
        if grant:
            # No local HTTP server or media proxy. Closing stdin revokes the grant.
            print(json.dumps({"url": endpoint, "headers": auth}), flush=True)
            await asyncio.sleep(1800)
            return
        async with client.ws_connect(endpoint, headers=auth, compress=0) as socket:
            msg = await socket.receive_json(timeout=10)
            if msg.get("type") != "ready" or msg.get("protocol") != VERSION:
                raise RuntimeError("Incorrect protocol")
            print("Drive handshake OK. No microphone, screen or desktop input used.")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Check authenticated websocket only")
    mode.add_argument("--grant", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(sig, task.cancel)
    if args.grant:
        # EOF covers a user stop, normal quit or Mac client crash, including during warmup.
        def stopped():
            loop.remove_reader(sys.stdin)
            task.cancel()

        loop.add_reader(sys.stdin, stopped)
    try:
        await connect(args.grant)
    except asyncio.CancelledError:
        pass
    finally:
        if args.grant:
            loop.remove_reader(sys.stdin)


if __name__ == "__main__":
    asyncio.run(main())
