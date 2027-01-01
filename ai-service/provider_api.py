"""Provider transport. Keeps credential headers and upstream failures server-side."""
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
import json
import logging
import random
import re
import time

import anyio
import httpx
from fastapi import HTTPException

from evidence import CLAIM_RESPONSE_SCHEMA
from provider_config import GEMINI_PREFIX, ProviderSettings

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/"
logger = logging.getLogger("uvicorn.error")
transport = ContextVar("provider_transport", default=None)
correlation = ContextVar("provider_correlation", default="")
LIMITS = httpx.Limits(max_connections=16, max_keepalive_connections=8, keepalive_expiry=30)
FIRST_DELTA_TIMEOUT = 50
PROVIDER_CLOSE_TIMEOUT = 2


class ProviderError(HTTPException):
    def __init__(self, code: str, status: int = 502):
        super().__init__(status, "AI provider request failed", headers={"X-Provider-Error": code})
        self.code = code


def resolved_model(settings: ProviderSettings, requested: str, reported: object) -> str:
    if not isinstance(reported, str):
        return requested
    if requested.startswith(GEMINI_PREFIX):
        reported = GEMINI_PREFIX + reported.removeprefix("models/").removeprefix(GEMINI_PREFIX)
        valid = re.fullmatch(r"gemini/gemini-[a-z0-9][a-z0-9.-]{0,84}", reported)
    else:
        valid = (not reported.startswith((GEMINI_PREFIX, "local-"))
                 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:+/-]{0,99}", reported))
    return reported if valid and not settings.contains_key(reported) else requested


def upstream_request_id(headers: httpx.Headers) -> str:
    identifier = headers.get("x-request-id", "")
    return identifier if re.fullmatch(r"(?:req_[a-fA-F0-9]{16,64}|[a-fA-F0-9-]{32,36})", identifier) else "unavailable"


def provider_post(url, **kwargs):
    active = transport.get()
    if active is None:
        return httpx.post(url, follow_redirects=False, trust_env=False, **kwargs)
    return active[0].post(url, **kwargs)


def _request(settings: ProviderSettings, url: str, headers: dict, payload: dict, timeout: int,
             *, retry_connect_timeout: bool = False) -> dict:
    try:
        attempts = 2 if retry_connect_timeout else 1
        for attempt in range(attempts):
            started = time.monotonic()
            failure = ""
            try:
                response = provider_post(url, json=payload, headers=headers,
                                         timeout=httpx.Timeout(timeout, connect=5, pool=2, write=10))
                response.raise_for_status()
                break
            except httpx.ConnectTimeout as error:
                failure = type(error).__name__
                if attempt + 1 == attempts:
                    raise
            except httpx.HTTPError as error:
                failure = type(error).__name__
                raise
            finally:
                logger.info("rag.provider_attempt request_id=%s operation=%s attempt=%d elapsed_ms=%d failure=%s",
                            correlation.get(), "embedding" if retry_connect_timeout else "generation",
                            attempt + 1, (time.monotonic() - started) * 1000, failure or "none")
            time.sleep(random.uniform(0.1, 0.25))
        if settings.contains_key(response.text):
            raise ValueError
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError
        return result
    except httpx.TimeoutException:
        raise HTTPException(504, "AI provider request timed out") from None
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "AI provider request failed") from None


def _gemini_request(settings: ProviderSettings, payload: dict, *, stream: bool = False):
    model = payload["model"]
    if not settings.gemini_key:
        raise HTTPException(503, "Gemini generation is unavailable")
    if model not in settings.gemini_models:
        raise HTTPException(422, "The selected model is unavailable")
    system, user = payload["messages"]
    generation_config = {"maxOutputTokens": payload["max_completion_tokens"]}
    if model == "gemini/gemini-3.5-flash-lite":
        generation_config["thinkingConfig"] = {"thinkingLevel": "minimal"}
    if "response_format" in payload:
        generation_config.update(responseMimeType="application/json", responseJsonSchema=CLAIM_RESPONSE_SCHEMA)
    operation = ":streamGenerateContent?alt=sse" if stream else ":generateContent"
    return (GEMINI_ENDPOINT + model.removeprefix(GEMINI_PREFIX) + operation,
        {"x-goog-api-key": settings.gemini_key},
        {
            "systemInstruction": {"parts": [{"text": system["content"]}]},
            "contents": [{"role": "user", "parts": [{"text": user["content"]}]}],
            "generationConfig": generation_config,
        },
    )


def _gemini(settings: ProviderSettings, payload: dict) -> dict:
    url, headers, body = _gemini_request(settings, payload)
    result = _request(settings, url, headers, body, 110)
    try:
        candidates = result.get("candidates", [])
        candidate = candidates[0] if candidates else {}
        parts = candidate.get("content", {}).get("parts", [])
        if not isinstance(parts, list) or any(not isinstance(part, dict) for part in parts):
            raise ValueError
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        if candidate.get("finishReason") not in {None, "STOP"} or not text:
            text = '{"claims":[]}' if "response_format" in payload else ""
        if settings.contains_key(text):
            raise ValueError
        metadata = result.get("usageMetadata", {})
        if not isinstance(metadata, dict):
            raise ValueError
        usage = _gemini_usage(metadata)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        raise HTTPException(502, "AI provider returned an invalid response") from None
    return {"choices": [{"message": {"content": text}}], "usage": usage, "model": result.get("modelVersion")}


def _gemini_usage(metadata: dict) -> dict:
    usage = {}
    for target, source in (("prompt_tokens", "promptTokenCount"), ("total_tokens", "totalTokenCount")):
        if type(value := metadata.get(source)) is int and value >= 0:
            usage[target] = value
    fields = ("candidatesTokenCount", "thoughtsTokenCount")
    counts = [metadata.get(field, 0) for field in fields]
    if any(field in metadata for field in fields) and all(type(count) is int and count >= 0 for count in counts):
        usage["completion_tokens"] = sum(counts)
    return usage


@asynccontextmanager
async def _provider_response(client: httpx.AsyncClient, url: str, headers: dict, body: dict):
    request = client.build_request("POST", url, json=body, headers={**headers, "Accept": "text/event-stream"})
    response = await client.send(request, stream=True)
    try:
        yield response
    finally:
        # The ASGI disconnect scope may already be cancelled when this stream unwinds.
        with anyio.move_on_after(PROVIDER_CLOSE_TIMEOUT, shield=True) as cleanup:
            await response.aclose()
        if cleanup.cancelled_caught:
            logger.warning("rag.provider_close_timeout request_id=%s", correlation.get())


async def stream_provider(settings: ProviderSettings, payload: dict):
    """Yield provider deltas and require the provider's explicit completion signal."""
    gemini = payload["model"].startswith(GEMINI_PREFIX)
    if gemini:
        url, headers, body = _gemini_request(settings, payload, stream=True)
    else:
        if not settings.openai_key or payload["model"] not in settings.openai_models:
            raise HTTPException(503, "OpenAI generation is unavailable")
        url = settings.openai_url + "/chat/completions"
        headers = {"Authorization": "Bearer " + settings.openai_key}
        body = {**openai_chat_payload(payload), "stream": True, "stream_options": {"include_usage": True}}

    finish = None
    usage = {}
    reported_model = None
    terminal = False
    size = 0
    phase = "response_headers"
    started = time.monotonic()
    failure = ""
    upstream_status = None
    active = transport.get()
    client = active[1] if active is not None else httpx.AsyncClient(timeout=httpx.Timeout(45, connect=5, pool=2, write=10), trust_env=False)
    try:
        async with asyncio.timeout(110):
            async with asyncio.timeout(FIRST_DELTA_TIMEOUT) as first_delta:
                async with _provider_response(client, url, headers, body) as response:
                    upstream_status = response.status_code
                    response.raise_for_status()
                    if not response.headers.get("content-type", "").startswith("text/event-stream"):
                        raise ValueError
                    logger.info("rag.provider_headers request_id=%s provider=%s elapsed_ms=%d upstream_request_id=%s",
                                correlation.get(), "gemini" if gemini else "openai",
                                (time.monotonic() - started) * 1000, upstream_request_id(response.headers))
                    phase = "first_delta"
                    event = []
                    async for line in response.aiter_lines():
                        size += len(line) + 1
                        if size > 1_000_000:
                            raise ValueError
                        if line.startswith("data:"):
                            event.append(line[5:].removeprefix(" "))
                        if line or not event:
                            continue
                        data = "\n".join(event)
                        event.clear()
                        if not gemini and data == "[DONE]":
                            terminal = True
                            break
                        item = json.loads(data)
                        if not isinstance(item, dict) or "error" in item:
                            raise ValueError
                        version = item.get("modelVersion" if gemini else "model")
                        if isinstance(version, str):
                            reported_model = version
                        choices = item.get("candidates" if gemini else "choices") or []
                        choice = choices[0] if choices else {}
                        if gemini:
                            finish = choice.get("finishReason") or finish
                            parts = choice.get("content", {}).get("parts", [])
                            text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
                            usage.update(_gemini_usage(item.get("usageMetadata", {})))
                        else:
                            finish = choice.get("finish_reason") or finish
                            text = choice.get("delta", {}).get("content")
                            usage.update(item.get("usage") or {})
                        if text is not None and not isinstance(text, str):
                            raise ValueError
                        if text:
                            if phase == "first_delta":
                                first_delta.reschedule(None)
                                logger.info("rag.provider_first_delta request_id=%s provider=%s elapsed_ms=%d",
                                            correlation.get(), "gemini" if gemini else "openai",
                                            (time.monotonic() - started) * 1000)
                                phase = "stream_body"
                            yield text, None
        if (gemini and finish != "STOP") or (not gemini and (not terminal or finish != "stop")):
            raise ValueError
    except (TimeoutError, httpx.TimeoutException) as error:
        failure = type(error).__name__
        raise HTTPException(504, "AI provider stream timed out") from None
    except httpx.HTTPStatusError as error:
        failure = type(error).__name__
        code = {401: "provider_credentials", 403: "provider_credentials", 404: "provider_model_unavailable",
                429: "provider_quota"}.get(error.response.status_code, "provider_connection")
        raise ProviderError(code) from None
    except httpx.RequestError as error:
        failure = type(error).__name__
        raise ProviderError("provider_connection") from None
    except (httpx.HTTPError, AttributeError, TypeError, ValueError) as error:
        failure = type(error).__name__
        raise HTTPException(502, "AI provider stream was interrupted") from None
    except (GeneratorExit, asyncio.CancelledError) as error:
        failure = type(error).__name__
        raise
    finally:
        if active is None:
            with anyio.move_on_after(PROVIDER_CLOSE_TIMEOUT, shield=True):
                await client.aclose()
        logger.info("rag.provider_stream request_id=%s provider=%s model=%s status=%s phase=%s elapsed_ms=%d failure=%s usage_seen=%s",
                    correlation.get(), "gemini" if gemini else "openai", payload["model"], upstream_status, phase,
                    (time.monotonic() - started) * 1000, failure or "none", bool(usage))
    yield "", {**usage, "_reported_model": reported_model} if reported_model else usage


def openai_chat_payload(payload: dict) -> dict:
    model = payload["model"]
    if model == "gpt-6-luna" or model.startswith("gpt-6-luna-"):
        return {**payload, "reasoning_effort": "none"}
    return payload


def call_provider(settings: ProviderSettings, path: str, payload: dict) -> dict:
    if path == "chat/completions" and payload["model"].startswith(GEMINI_PREFIX):
        return _gemini(settings, payload)
    if not settings.openai_key:
        raise HTTPException(503, "OpenAI processing is unavailable")
    return _request(settings, settings.openai_url + "/" + path, {"Authorization": "Bearer " + settings.openai_key},
                    payload if path == "embeddings" else openai_chat_payload(payload),
                    35 if path == "embeddings" else 110, retry_connect_timeout=path == "embeddings")
