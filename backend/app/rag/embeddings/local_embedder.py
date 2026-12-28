from __future__ import annotations

import importlib
import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Literal

from app.rag.embeddings.client import EmbeddingError, EmbeddingResult

logger = logging.getLogger(__name__)

# Avoid noisy symlink privilege warnings on standard Windows accounts
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

DEFAULT_LOCAL_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"
MULTILINGUAL_E5_SMALL_HF_REPO = "Xenova/multilingual-e5-small"
MULTILINGUAL_E5_SMALL_CACHE_MARKER = "multilingual-e5-small"
MULTILINGUAL_E5_SMALL_EST_MB = 118.0

_lock = threading.Lock()
_custom_models_registered = False
_cached_model_key: tuple[str, str] | None = None
_cached_model: Any = None
_cached_availability: dict[tuple[str, str], tuple[float, bool]] = {}


def get_fastembed_import_error() -> str | None:
    """Returns None when fastembed is importable, otherwise the real import error message."""
    importlib.invalidate_caches()
    try:
        import fastembed  # noqa: F401

        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def is_fastembed_available() -> bool:
    return get_fastembed_import_error() is None


def get_default_fastembed_cache_dir() -> Path:
    return Path(__file__).resolve().parents[4] / "data" / "indexes" / "models" / "fastembed"


def _cache_marker_for_model(model: str) -> str:
    return model.split("/")[-1].lower()


def dir_has_complete_model(cache_dir: Path, model: str = DEFAULT_LOCAL_EMBEDDING_MODEL) -> bool:
    """Checks that a real non-empty ONNX model file exists (not just an empty/partial folder)."""
    if not cache_dir.exists():
        return False
    marker = _cache_marker_for_model(model)
    for child in cache_dir.iterdir():
        if child.is_dir() and marker in child.name.lower():
            try:
                if any(
                    f.is_file() and f.suffix.lower() == ".onnx" and f.stat().st_size > 1_000_000
                    for f in child.rglob("*.onnx")
                ):
                    return True
            except OSError:
                continue
    return False


def remove_incomplete_model_cache(cache_dir: Path, model: str = DEFAULT_LOCAL_EMBEDDING_MODEL) -> None:
    """Deletes partial/interrupted model directories so retries download cleanly."""
    if not cache_dir.exists():
        return
    marker = _cache_marker_for_model(model)
    for child in list(cache_dir.iterdir()):
        if child.is_dir() and marker in child.name.lower():
            has_onnx = any(
                f.is_file() and f.suffix.lower() == ".onnx" and f.stat().st_size > 1_000_000
                for f in child.rglob("*.onnx")
            )
            if not has_onnx:
                shutil.rmtree(child, ignore_errors=True)


def model_cache_size_bytes(cache_dir: Path, model: str = DEFAULT_LOCAL_EMBEDDING_MODEL) -> int:
    """Counts downloaded bytes for ``model`` inside ``cache_dir`` for live progress bars."""
    if not cache_dir.exists():
        return 0
    marker = _cache_marker_for_model(model)
    total = 0
    for child in cache_dir.iterdir():
        if child.is_dir() and marker in child.name.lower():
            for f in child.rglob("*"):
                if f.is_file():
                    try:
                        total += f.stat().st_size
                    except OSError:
                        pass
    return total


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
    """Returns True only when fastembed is importable AND a complete ONNX model is cached on disk."""
    key = (str((cache_dir or get_default_fastembed_cache_dir()).resolve()), model)
    now = time.monotonic()
    hit = _cached_availability.get(key)
    if hit and hit[0] > now and hit[1]:
        return True
    if not is_fastembed_available():
        return False
    dirs = [get_default_fastembed_cache_dir()]
    if cache_dir is not None:
        dirs.insert(0, cache_dir)
    ok = any(dir_has_complete_model(d, model) for d in dirs)
    if ok:
        _cached_availability[key] = (now + 30.0, True)
    else:
        _cached_availability.pop(key, None)
    return ok


def _get_model(model_name: str, cache_dir: Path) -> Any:
    global _cached_model_key, _cached_model
    repo_cache = get_default_fastembed_cache_dir()
    local_has_model = dir_has_complete_model(cache_dir, model_name)
    repo_has_model = dir_has_complete_model(repo_cache, model_name)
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
