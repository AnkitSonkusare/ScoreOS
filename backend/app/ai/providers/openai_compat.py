from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.rag.embeddings.client import EmbeddingError, embed_texts

logger = logging.getLogger(__name__)


class AIProviderError(Exception):
    pass


def _build_headers(api_key: str | None, provider_type: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if provider_type == "openrouter":
        headers["X-Title"] = "ScoreOS Academic OS"
    return headers


def normalize_base_url(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/embeddings", "/models"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)].rstrip("/")
            break
    return clean


def _chat_endpoint(base_url: str) -> str:
    clean = normalize_base_url(base_url)
    return f"{clean}/chat/completions"


def _models_endpoint(base_url: str) -> str:
    clean = normalize_base_url(base_url)
    return f"{clean}/models"


async def list_models(
    *,
    base_url: str,
    api_key: str | None,
    provider_type: str = "openai_compatible",
    timeout_seconds: int = 20,
) -> list[str]:
    endpoint = _models_endpoint(base_url)
    headers = _build_headers(api_key, provider_type)
    async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=False) as client:
        try:
            resp = await client.get(endpoint, headers=headers)
        except httpx.TimeoutException:
            raise AIProviderError(
                f"Connection to {base_url} timed out after {timeout_seconds}s"
            ) from None
        except httpx.HTTPError as exc:
            detail = str(exc).strip() or type(exc).__name__
            raise AIProviderError(f"Could not connect to {base_url}: {detail}") from exc
    if resp.status_code >= 400:
        raise AIProviderError(f"Provider returned HTTP {resp.status_code}: {resp.text[:300]}")
    payload = resp.json()
    items = payload.get("data") or payload.get("models") or []
    ids: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                mid = item.get("id") or item.get("name")
                if mid:
                    ids.append(str(mid))
            elif isinstance(item, str):
                ids.append(item)
    return sorted(set(ids))


async def test_connection(
    *,
    base_url: str,
    api_key: str | None,
    provider_type: str = "openai_compatible",
    chat_model: str | None = None,
    embedding_model: str | None = None,
    timeout_seconds: int = 25,
) -> dict[str, Any]:
    start = time.perf_counter()
    models_found = 0
    chat_ok: bool | None = None
    embedding_ok: bool | None = None
    notes: list[str] = []

    try:
        models = await list_models(
            base_url=base_url,
            api_key=api_key,
            provider_type=provider_type,
            timeout_seconds=timeout_seconds,
        )
        models_found = len(models)
        notes.append(f"Endpoint reachable ({models_found} model(s) listed)")
    except AIProviderError as exc:
        # Some compatible servers restrict /models; fall back to testing chat/embeddings directly
        notes.append(f"/models check skipped ({exc})")

    if chat_model:
        try:
            endpoint = _chat_endpoint(base_url)
            headers = _build_headers(api_key, provider_type)
            async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=False) as client:
                resp = await client.post(
                    endpoint,
                    headers=headers,
                    json={
                        "model": chat_model,
                        "messages": [{"role": "user", "content": "Reply with OK."}],
                        "max_tokens": 8,
                        "temperature": 0,
                    },
                )
            if resp.status_code < 400:
                chat_ok = True
                notes.append(f"Chat model '{chat_model}' responded")
            else:
                chat_ok = False
                notes.append(f"Chat model error HTTP {resp.status_code}: {resp.text[:180]}")
        except httpx.TimeoutException:
            chat_ok = False
            notes.append(
                f"Chat probe timed out after {timeout_seconds}s (if this is a local Ollama model, it may still be warming up — try again once loaded)"
            )
        except httpx.HTTPError as exc:
            chat_ok = False
            detail = str(exc).strip() or type(exc).__name__
            notes.append(f"Chat probe failed: {detail}")

    if embedding_model:
        try:
            res = await embed_texts(
                base_url=base_url,
                api_key=api_key,
                model=embedding_model,
                texts=["ScoreOS connection test"],
                timeout_seconds=timeout_seconds,
            )
            embedding_ok = res.dimension > 0
            notes.append(f"Embedding model '{embedding_model}' returned {res.dimension}-d vector")
        except EmbeddingError as exc:
            embedding_ok = False
            notes.append(f"Embedding check failed: {exc}")

    latency_ms = int((time.perf_counter() - start) * 1000)
    ok = (
        (chat_ok is not False)
        and (embedding_ok is not False)
        and (chat_ok is True or embedding_ok is True or models_found > 0)
    )
    return {
        "ok": ok,
        "status": "connected" if ok else "error",
        "message": " · ".join(notes) if notes else "No models or endpoint response verified.",
        "latency_ms": latency_ms,
        "models_found": models_found,
        "chat_ok": chat_ok,
        "embedding_ok": embedding_ok,
    }


_TRANSIENT_CHAT_STATUSES = (429, 502, 503, 504, 520, 522, 524)


async def complete_chat_text(
    *,
    base_url: str,
    api_key: str | None,
    provider_type: str,
    model: str,
    messages: list[dict[str, Any]],
    temperature: float = 0.2,
    max_tokens: int = 380,
    timeout_seconds: int = 18,
    usage_out: dict[str, Any] | None = None,
) -> str:
    """Non-streaming chat helper with transient 429/5xx retries & backoff."""
    import asyncio

    endpoint = _chat_endpoint(base_url)
    headers = _build_headers(api_key, provider_type)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        "reasoning_effort": "none",
    }
    max_attempts = 4
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds, connect=10.0), follow_redirects=False) as client:
        for attempt in range(max_attempts):
            try:
                resp = await client.post(endpoint, headers=headers, json=payload)
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_err = AIProviderError(f"Connection error: {exc}")
                if attempt < max_attempts - 1:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                raise last_err from exc

            if resp.status_code >= 400:
                detail = resp.text[:300]
                low = detail.lower()
                if (
                    attempt < max_attempts - 1
                    and resp.status_code in (400, 422)
                    and "reasoning_effort" in payload
                    and any(t in low for t in ("reasoning", "unknown", "unrecognized", "extra"))
                ):
                    payload.pop("reasoning_effort", None)
                    continue
                last_err = AIProviderError(f"HTTP {resp.status_code}: {detail}")
                if resp.status_code in _TRANSIENT_CHAT_STATUSES and attempt < max_attempts - 1:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                raise last_err

            data = resp.json()
            if usage_out is not None and isinstance(data.get("usage"), dict):
                usage_out.update(data["usage"])
            choices = data.get("choices") or []
            if not choices:
                return ""
            msg = choices[0].get("message") or {}
            raw = msg.get("content", "")
            if isinstance(raw, list):
                return " ".join(str(p.get("text", "")) for p in raw if isinstance(p, dict)).strip()
            return str(raw or "").strip()
    if last_err is not None:
        raise last_err
    return ""


async def stream_chat_completion(
    *,
    base_url: str,
    api_key: str | None,
    provider_type: str,
    model: str,
    messages: list[dict[str, Any]],
    temperature: float = 0.3,
    max_tokens: int | None = None,
    timeout_seconds: int = 180,
    reasoning_effort: str | None = None,
    usage_out: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Streams delta text tokens from any OpenAI-compatible SSE chat completion endpoint."""
    endpoint = _chat_endpoint(base_url)
    headers = _build_headers(api_key, provider_type)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
    }
    if usage_out is not None:
        payload["stream_options"] = {"include_usage": True}
    # Only send max_tokens when explicitly > 0 so models run at full capacity by default
    if max_tokens is not None and max_tokens > 0:
        payload["max_tokens"] = max_tokens
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort

    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds, connect=15.0), follow_redirects=False) as client:
        for attempt in range(3):
            try:
                async with client.stream("POST", endpoint, headers=headers, json=payload) as resp:
                    if resp.status_code >= 400:
                        body = await resp.aread()
                        detail = body.decode("utf-8", errors="replace")[:400]
                        low = detail.lower()
                        # Strip optional fields gracefully if a strict provider rejects them
                        if (
                            attempt < 2
                            and resp.status_code in (400, 422)
                            and "stream_options" in payload
                            and any(t in low for t in ("stream_options", "include_usage", "unknown", "unrecognized", "extra"))
                        ):
                            payload.pop("stream_options", None)
                            continue
                        if (
                            attempt < 2
                            and resp.status_code in (400, 422)
                            and "reasoning_effort" in payload
                            and any(t in low for t in ("reasoning", "unknown", "unrecognized", "extra"))
                        ):
                            payload.pop("reasoning_effort", None)
                            continue
                        raise AIProviderError(f"AI provider returned HTTP {resp.status_code}: {detail}")

                    content_type = resp.headers.get("content-type", "")
                    # Handle providers that ignore stream=true and reply with plain JSON
                    if "application/json" in content_type and "text/event-stream" not in content_type:
                        raw = await resp.aread()
                        data = json.loads(raw.decode("utf-8", errors="replace"))
                        if usage_out is not None and isinstance(data.get("usage"), dict):
                            usage_out.update(data["usage"])
                        choices = data.get("choices") or []
                        if choices:
                            msg = choices[0].get("message") or {}
                            text = msg.get("content")
                            if isinstance(text, str) and text:
                                yield text
                        return

                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        if line.startswith(":"):
                            continue
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if "error" in chunk:
                            err = chunk["error"]
                            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                            raise AIProviderError(msg)
                        if usage_out is not None and isinstance(chunk.get("usage"), dict):
                            usage_out.update(chunk["usage"])
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if isinstance(text, str) and text:
                            yield text
                    return
            except httpx.TimeoutException:
                raise AIProviderError(
                    f"Connection to AI provider timed out after {timeout_seconds}s"
                ) from None
            except httpx.HTTPError as exc:
                detail = str(exc).strip() or type(exc).__name__
                raise AIProviderError(f"Connection to AI provider failed: {detail}") from exc
