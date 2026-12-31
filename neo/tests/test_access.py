from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import ClientSession, web

import connect
from neo_drive.protocol import VERSION


@pytest.mark.asyncio
async def test_health_503_is_retryable_only_before_stream(monkeypatch):
    responses = [503, 200]

    async def health(_):
        return web.json_response(
            {"ready": True, "protocol": VERSION, "tp_size": 2, "architecture": "Skydive-Neo-OSS"},
            status=responses.pop(0),
        )

    app = web.Application()
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        monkeypatch.setattr(connect.asyncio, "sleep", AsyncMock())
        async with ClientSession() as client:
            await connect.ready(client, f"http://127.0.0.1:{runner.addresses[0][1]}", {})
        assert not responses
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_token_revoked_on_failure(monkeypatch):
    token = SimpleNamespace(token_id="id", token_secret="synthetic")
    tokens = SimpleNamespace(
        create=SimpleNamespace(aio=AsyncMock(return_value=token)),
        list=SimpleNamespace(aio=AsyncMock(return_value=[token])),
        delete=SimpleNamespace(aio=AsyncMock()),
    )
    monkeypatch.setattr(
        connect.modal.Workspace, "from_context", lambda: SimpleNamespace(proxy_tokens=tokens)
    )
    with pytest.raises(RuntimeError, match="test failure"):
        async with connect.proxy_token() as headers:
            assert headers == {"Modal-Key": "id", "Modal-Secret": "synthetic"}
            raise RuntimeError("test failure")
    tokens.delete.aio.assert_awaited_once_with("id")
