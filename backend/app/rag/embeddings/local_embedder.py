from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Literal

from app.rag.embeddings.client import EmbeddingError, EmbeddingResult

logger = logging.getLogger(__name__)

DEFAULT_LOCAL_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"
MULTILINGUAL_E5_SMALL_HF_REPO = "Xenova/multilingual-e5-small"
MULTILINGUAL_E5_SMALL_CACHE_MARKER = "multilingual-e5-small"

_lock = threading.Lock()
_custom_models_registered = False
_cached_model_key: tuple[str, str] | None = None
_cached_model: Any = None


def is_fastembed_available() -> bool:
    try:
        import fastembed  # noqa: F401

        return True
    except Exception:
        return False


def get_default_fastembed_cache_dir() -> Path:
    return Path(__file__).resolve().parents[4] / "data" / "indexes" / "models" / "fastembed"


def _cache_marker_for_model(model: str) -> str:
    return model.split("/")[-1].lower()


def _ensure_custom_models_registered() -> None:
    global _custom_models_registered
    if _custom_models_registered:
        return
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType

    try:
        supported = {m.get("model", "").lower() for m in TextEmbedding.list_supported_models()}
        if DEFAULT_LOCAL_EMBEDDING_MODEL.lower() not in supported:
            TextEmbedding.add_custom_model(
                model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                pooling=PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=MULTILINGUAL_E5_SMALL_HF_REPO),
                dim=384,
                model_file="onnx/model_quantized.onnx",
                description="Multilingual E5 Small (384-dim, 100+ languages, quantized ONNX for low-end CPUs)",
                license="mit",
                size_in_gb=0.12,
                additional_files=["sentencepiece.bpe.model"],
            )
    except ValueError:
        # Already registered in this Python process
        pass
    _custom_models_registered = True


def is_fastembed_model_cached(
    cache_dir: Path | None = None,
    model: str = DEFAULT_LOCAL_EMBEDDING_MODEL,
) -> bool:
    """Checks whether the local ONNX embedding model is already cached on disk (avoids surprise downloads on low-end PCs)."""
    if not is_fastembed_available():
        return False
    marker = _cache_marker_for_model(model)
    dirs = [get_default_fastembed_cache_dir()]
    if cache_dir is not None:
        dirs.insert(0, cache_dir)
    for d in dirs:
        if d.exists() and any(marker in p.name.lower() for p in d.iterdir()):
            return True
    return False


def _get_model(model_name: str, cache_dir: Path) -> Any:
    global _cached_model_key, _cached_model
    marker = _cache_marker_for_model(model_name)
    # Reuse repo-level pre-downloaded model cache if present so isolated runs never re-download ~118 MB
    repo_cache = get_default_fastembed_cache_dir()
    local_has_model = cache_dir.exists() and any(marker in p.name.lower() for p in cache_dir.iterdir())
    repo_has_model = repo_cache.exists() and any(marker in p.name.lower() for p in repo_cache.iterdir())
    effective_cache = repo_cache if (repo_has_model and not local_has_model) else cache_dir
    resolved = str(effective_cache.resolve())
    key = (model_name, resolved)
    with _lock:
        if _cached_model is not None and _cached_model_key == key:
            return _cached_model
        try:
            from fastembed import TextEmbedding

            _ensure_custom_models_registered()
            effective_cache.mkdir(parents=True, exist_ok=True)
            logger.info("Loading local FastEmbed model '%s' (cache: %s)", model_name, resolved)
            _cached_model = TextEmbedding(model_name=model_name, cache_dir=resolved)
            _cached_model_key = key
            return _cached_model
        except Exception as exc:
            raise EmbeddingError(f"Could not initialize local embedding model '{model_name}': {exc}") from exc


def _apply_model_prefix(text: str, model: str, input_type: Literal["passage", "query"]) -> str:
    stripped = text[:8000].strip() if text and text.strip() else " "
    if "e5" in model.lower():
        low = stripped.lower()
        if not (low.startswith("query:") or low.startswith("passage:")):
            return f"{input_type}: {stripped}"
    return stripped


def embed_texts_local(
    texts: list[str],
    *,
    model: str = DEFAULT_LOCAL_EMBEDDING_MODEL,
    cache_dir: Path,
    batch_size: int = 32,
    input_type: Literal["passage", "query"] = "passage",
) -> EmbeddingResult:
    """Computes dense embeddings 100% locally on CPU via FastEmbed (ONNX).

    Applies ``passage: `` / ``query: `` prefixes automatically for E5 models such as
    ``intfloat/multilingual-e5-small``.
    """
    if not texts:
        return EmbeddingResult(vectors=[], dimension=0, model=model)
    embedder = _get_model(model, cache_dir)
    prepared = [_apply_model_prefix(t, model, input_type) for t in texts]
    try:
        vectors = [vec.tolist() for vec in embedder.embed(prepared, batch_size=batch_size)]
    except Exception as exc:
        raise EmbeddingError(f"Local embedding failed: {exc}") from exc
    dim = len(vectors[0]) if vectors else 0
    return EmbeddingResult(vectors=vectors, dimension=dim, model=model)
