from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)


def _normalize_embedding_endpoint(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions", "/models", "/embeddings"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)].rstrip("/")
            break
    return f"{clean}/embeddings"


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    dimension: int
    model: str


class EmbeddingError(Exception):
    pass


async def embed_texts(
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    texts: list[str],
    timeout_seconds: int = 60,
    batch_size: int = 32,
) -> EmbeddingResult:
    """Generates embeddings using any OpenAI-compatible ``/embeddings`` endpoint."""
    if not texts:
        return EmbeddingResult(vectors=[], dimension=0, model=model)

    endpoint = _normalize_embedding_endpoint(base_url)

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    all_vectors: list[list[float]] = []
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        for i in range(0, len(texts), batch_size):
            batch = [t[:16000] if t else " " for t in texts[i : i + batch_size]]
            payload = {"model": model, "input": batch}
            resp = None
            for attempt in range(1, 4):
                try:
                    resp = await client.post(endpoint, headers=headers, json=payload)
                except httpx.HTTPError as exc:
                    if attempt < 3:
                        await asyncio.sleep(0.8 * attempt)
                        continue
                    raise EmbeddingError(f"Embedding endpoint unreachable: {exc}") from exc
                if resp.status_code in (429, 502, 503, 504) and attempt < 3:
                    await asyncio.sleep(1.2 * attempt)
                    continue
                break
            assert resp is not None

            if resp.status_code >= 400:
                detail = resp.text[:300]
                raise EmbeddingError(f"Embedding API returned HTTP {resp.status_code}: {detail}")

            data = resp.json()
            items = data.get("data")
            if not isinstance(items, list) or len(items) != len(batch):
                raise EmbeddingError("Embedding API returned an unexpected response format.")
            items_sorted = sorted(items, key=lambda x: x.get("index", 0))
            for item in items_sorted:
                vec = item.get("embedding")
                if not isinstance(vec, list) or not vec:
                    raise EmbeddingError("Embedding vector was missing or empty.")
                all_vectors.append([float(v) for v in vec])

    dimension = len(all_vectors[0]) if all_vectors else 0
    return EmbeddingResult(vectors=all_vectors, dimension=dimension, model=model)
