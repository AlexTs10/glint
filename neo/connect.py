# /// script
# requires-python = ">=3.12"
# dependencies = ["modal==1.5.1", "aiohttp>=3.12,<4"]
# ///
"""Bridge the native Skydive-Neo macOS app to one private Modal Server."""

import argparse
import asyncio
import os
import re
import signal
import time
from contextlib import asynccontextmanager
from pathlib import Path

import modal
from aiohttp import ClientError, ClientSession, ClientTimeout, TCPConnector, web

HOME = Path.home() / "Applications" / "Skydive Neo"
LOCAL = "http://127.0.0.1:18710"
ENVIRONMENT = os.environ.get("MODAL_ENVIRONMENT", "main")
POSTS = ("reset", "config", "hot_reload", "pre_encode_screen", "pre_encode_screen_bin",
         "pre_stream_audio", "pre_stream_audio_bin", "step_live_bin")


def bridge(client, remote, auth):
    async def forward(req):
        # The native client only speaks HTTP on loopback.
        if req.host != LOCAL.split("//")[1] or "Origin" in req.headers or "Sec-Fetch-Site" in req.headers:
            raise web.HTTPForbidden()
        headers = {k: v for k, v in req.headers.items()
                   if k.lower() == "content-type" or k.lower().startswith("x-")}
        body = await req.read()
        try:
            async with client.request(req.method, remote + req.path, headers={**headers, **auth},
                                      data=body or None, allow_redirects=False) as response:
                return web.Response(status=response.status, body=await response.read(),
                                    content_type="application/json")
        except (ClientError, TimeoutError):
            raise web.HTTPBadGateway(text="Neo unavailable. Check the Modal server.") from None

    app = web.Application(client_max_size=32 * 1024**2)
    app.router.add_get("/health", forward, allow_head=False)
    for endpoint in POSTS:
        app.router.add_post("/v1/duplex/" + endpoint, forward)
    return app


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
            async with client.get(remote + "/health", headers=auth, allow_redirects=False,
                                  timeout=ClientTimeout(total=12)) as r:
                if r.status == 200:
                    info = await r.json()
                    if not (info.get("ready") and info.get("architecture") == "Skydive-Neo-OSS"
                            and info.get("tp_size") == 2):
                        raise RuntimeError("Unexpected Neo health response")
                    print(f"Ready in {time.monotonic()-started:.1f}s on 2 × {info['gpu_name']}", flush=True)
                    return
                # The EU proxy can take a moment to see a newly scoped token.
                if r.status not in (502, 503, 504) and not (r.status in (401, 403) and attempt < 3):
                    raise RuntimeError(f"Modal health request failed (HTTP {r.status})")
        except (ClientError, TimeoutError):
            pass
        if attempt % 6 == 0:
            print(f"Waiting for the GPUs and Neo warmup ({time.monotonic()-started:.0f}s)…", flush=True)
        await asyncio.sleep(5)
    raise TimeoutError("Neo did not become ready")


async def run(*cmd):
    proc = await asyncio.create_subprocess_exec(*cmd)
    if await proc.wait():
        raise RuntimeError(f"{Path(cmd[0]).name} failed")


async def neo_running():
    executable = HOME / "SkydiveNeo.app/Contents/MacOS/SkydiveNeo"
    check = await asyncio.create_subprocess_exec(
        "/usr/bin/pgrep", "-u", str(os.getuid()), "-f", "^" + re.escape(str(executable)) + "( |$)",
        stdout=asyncio.subprocess.DEVNULL)
    return await check.wait() == 0


async def serve_desktop(client):
    while True:
        app = await asyncio.create_subprocess_exec(
            "open", "-W", "--env", f"SKYDIVE_SERVER_URL={LOCAL}", HOME / "SkydiveNeo.app")
        try:
            while app.returncode is None:
                try:
                    await asyncio.wait_for(app.wait(), 45)
                except TimeoutError:
                    async with client.get(LOCAL + "/health") as response:
                        response.raise_for_status()
            if app.returncode:
                raise RuntimeError("Could not open SkydiveNeo")
        finally:
            # Only stop the open -W helper, leaving the user's menu-bar app alone.
            if app.returncode is None:
                app.terminate()
                await app.wait()

        # macOS can quit and reopen Neo after a permission change. Attach to the
        # replacement only if it exists. An ordinary quit still ends the session.
        await asyncio.sleep(3)
        if not await neo_running():
            return


async def connect(check):
    cli = HOME / "skydiveneo-cli"
    if not cli.is_file() or not (HOME / "SkydiveNeo.app").is_dir():
        raise FileNotFoundError(f"Install the Neo app and CLI in {HOME}")
    workspace = modal.Workspace.from_context()
    await workspace.hydrate.aio()
    print(f"Starting Neo in {workspace.name}/{ENVIRONMENT}. Two H100s are billed while running.",
          flush=True)
    if check:
        print("Using synthetic audio and a generated desktop.", flush=True)
    else:
        print("Switch to a test desktop now. Neo can share your screen as soon as it opens.",
              flush=True)
    server = modal.Server.from_name("glint-neo", "Neo", environment_name=ENVIRONMENT)
    remote = (await server.get_url.aio() or "").rstrip("/")
    if not remote.startswith("https://"):
        raise RuntimeError("No HTTPS endpoint for glint-neo")
    async with ClientSession(timeout=ClientTimeout(total=88),
                             connector=TCPConnector(keepalive_timeout=60)) as client, proxy_token() as auth:
        runner = web.AppRunner(bridge(client, remote, auth), access_log=None, shutdown_timeout=2)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", 18710).start()
            async with asyncio.timeout(1200):
                await ready(client, remote, auth)
            await run(cli, "health", LOCAL)
            if check:
                await run(cli, "bench", LOCAL, "1", "non-thinking")
                return
            print("Neo will share the screen with your private Modal server.\n"
                  "Quit the app or press Control-C here to disconnect. This session lasts up to 30 minutes.",
                  flush=True)
            async with asyncio.timeout(1800):
                await serve_desktop(client)
        finally:
            await runner.cleanup()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Only run the native synthetic test")
    args = parser.parse_args()
    task = asyncio.current_task()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
    try:
        await connect(args.check)
    except (asyncio.CancelledError, TimeoutError) as e:
        print(str(e) or "Session ended. Disconnected from Modal.", flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
