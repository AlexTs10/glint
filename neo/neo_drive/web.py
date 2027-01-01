"""Single-tenant websocket service. No desktop history, audio or pixels in logs."""

import asyncio
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path

from aiohttp import web

from .backend import Backend
from .heads import Heads
from .protocol import LIMIT, VERSION, Invalid
from .session import Session

logger = logging.getLogger(__name__)


def application(engine_factory: Callable[[], Backend], metadata):
    app = web.Application(client_max_size=LIMIT)
    exclusive = asyncio.Lock()

    async def health(request):
        return web.json_response({**metadata, "protocol": VERSION, "busy": exclusive.locked()})

    async def drive(request):
        if request.headers.get("Origin") is not None:
            raise web.HTTPForbidden()
        if exclusive.locked():
            raise web.HTTPConflict(text="Already in use")
        async with exclusive:
            ws = web.WebSocketResponse(heartbeat=15, max_msg_size=LIMIT, compress=False)
            await ws.prepare(request)
            try:
                async with asyncio.timeout(1800):
                    await Session(ws, engine_factory()).run()
            except (Invalid, ValueError, asyncio.QueueFull, TimeoutError, ConnectionError) as exc:
                # Only protocol.Invalid carries fixed, content-free reason strings.
                reason = str(exc) if isinstance(exc, Invalid) else type(exc).__name__
                logger.warning("Drive ended (%s)", reason)
                await ws.close(code=1008, message=b"Stream ended or invalid media")
            except Exception:
                logger.exception("Drive worker failed")
                await ws.close(code=1011, message=b"Model worker failed")
            finally:
                await ws.close()
            return ws

    app.router.add_get("/health", health)
    app.router.add_get("/v1/drive", drive)
    return app


def serve(harness, gpu, info, host, port):
    from .native import Engine

    # This branch exists only in the isolated benchmark container. No training routes.
    study = os.getenv("NEO_STUDY_DIR")
    heads = Heads("stock", "stock")
    if study:
        if host != "127.0.0.1":
            raise ValueError("Isolated training requires loopback")
        from .study import prepare

        prepare(harness, Path(study))
    elif os.getenv("NEO_DRIVE_CHECKPOINT"):
        from .training import install

        heads = Heads.from_env(os.environ)
        install(harness, Path(os.environ["NEO_DRIVE_CHECKPOINT"]), heads=heads)

    metadata = {k: info[k] for k in ("ready", "gpu_name", "architecture", "tp_size")}
    if not study:
        metadata.update(speech_head=heads.speech, keyboard_head=heads.keyboard)
    app = application(lambda: Engine(harness, gpu), metadata)
    threading.Thread(
        target=web.run_app,
        args=(app,),
        name="drive-socket",
        daemon=True,
        kwargs={"host": host, "port": port, "handle_signals": False, "access_log": None},
    ).start()
