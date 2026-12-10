import asyncio
from types import SimpleNamespace

import anyio
from fastapi import HTTPException
import httpx
import pytest

import provider_api


@pytest.mark.parametrize(("path", "failure", "calls", "status"), [
    ("embeddings", httpx.ConnectTimeout, 2, None),
    ("embeddings", httpx.ReadTimeout, 1, 504),
    ("chat/completions", httpx.ConnectTimeout, 1, 504),
])
def test_transport_retries_only_embedding_connection_timeouts(monkeypatch, path, failure, calls, status):
    attempted = []
    waits = []

    def post(url, **kwargs):
        attempted.append(url)
        if len(attempted) == 1:
            raise failure("test timeout")
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": []})

    monkeypatch.setattr(provider_api.httpx, "post", post)
    monkeypatch.setattr(provider_api.time, "sleep", waits.append)
    settings = SimpleNamespace(openai_key="synthetic", openai_url="https://example.invalid",
                               contains_key=lambda _: False)
    payload = {"model": "gpt-4.1-mini" if path == "chat/completions" else "text-embedding-3-small"}
    if status:
        with pytest.raises(HTTPException) as error:
            provider_api.call_provider(settings, path, payload)
        assert error.value.status_code == status
    else:
        assert provider_api.call_provider(settings, path, payload) == {"data": []}
    assert len(attempted) == calls
    assert len(waits) == calls - 1
    if waits:
        assert 0.1 <= waits[0] <= 0.25


def test_app_lifetime_calls_share_pool_with_separate_request_headers(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(provider_api.httpx, "post", lambda *_, **__: pytest.fail("Unpooled request"))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        token = provider_api.transport.set((client, None))
        try:
            for key in ("synthetic-a", "synthetic-b"):
                settings = SimpleNamespace(openai_key=key, openai_url="https://example.invalid", contains_key=lambda _: False)
                assert provider_api.call_provider(settings, "embeddings", {"input": ["fixture"]}) == {"data": []}
        finally:
            provider_api.transport.reset(token)
    assert len(requests) == 2
    assert [request.headers["Authorization"] for request in requests] == ["Bearer synthetic-a", "Bearer synthetic-b"]


def test_first_delta_deadline_ignores_provider_keepalives(monkeypatch):
    async def scenario():
        response_closed = asyncio.Event()

        class SilentBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b": keepalive\n\n"
                await asyncio.Future()

            async def aclose(self):
                response_closed.set()

        transport = httpx.MockTransport(lambda _: httpx.Response(
            200, headers={"Content-Type": "text/event-stream"}, stream=SilentBody()))
        async with httpx.AsyncClient(transport=transport) as client:
            token = provider_api.transport.set((None, client))
            try:
                settings = SimpleNamespace(openai_key="synthetic", openai_url="https://example.invalid", openai_models=["test"])
                stream = provider_api.stream_provider(settings, {"model": "test"})
                with pytest.raises(HTTPException) as result:
                    await anext(stream)
                assert result.value.status_code == 504
                assert response_closed.is_set()
            finally:
                provider_api.transport.reset(token)

    monkeypatch.setattr(provider_api, "FIRST_DELTA_TIMEOUT", 0.03)
    asyncio.run(scenario())


def test_cancelling_consumer_allows_async_response_cleanup():
    async def scenario():
        response_closed = asyncio.Event()

        class PendingBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"choices":[{"delta":{"content":"provisional"}}]}\n\n'
                await asyncio.Future()

            async def aclose(self):
                await anyio.sleep(0)
                response_closed.set()

        upstream = httpx.MockTransport(lambda _: httpx.Response(
            200, headers={"Content-Type": "text/event-stream"}, stream=PendingBody()))
        async with httpx.AsyncClient(transport=upstream) as client:
            token = provider_api.transport.set((None, client))
            try:
                settings = SimpleNamespace(openai_key="synthetic", openai_url="https://example.invalid",
                                           openai_models=["test"])
                stream = provider_api.stream_provider(settings, {"model": "test"})
                with anyio.CancelScope() as scope:
                    assert await anext(stream) == ("provisional", None)
                    scope.cancel()
                    await stream.aclose()
                assert response_closed.is_set()
            finally:
                provider_api.transport.reset(token)

    asyncio.run(scenario())
