from __future__ import annotations

import base64
import json
import logging
import time
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.ai.prompts.academic import build_system_prompt
from app.ai.providers.capabilities import (
    check_model_image_capability,
    invalidate_image_capability_cache,
)
from app.ai.providers.openai_compat import (
    AIProviderError,
    list_models,
    normalize_base_url,
    stream_chat_completion,
    test_connection,
)
from app.core.config import Settings
from app.core.exceptions import NotFoundError, ScoreOSError
from app.core.logging_config import mask_api_key
from app.core.secrets import SecretStore
from app.document_processing.parsers.factory import parse_document
from app.document_processing.validators import IMAGE_EXTENSIONS, validate_upload
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.chat import (
    AIProviderConfig,
    Conversation,
    Message,
    MessageAttachment,
    MessageCitation,
)
from app.rag.context.assembler import assemble_context
from app.rag.embeddings.local_embedder import (
    DEFAULT_LOCAL_EMBEDDING_MODEL,
    embed_texts_local,
    is_fastembed_available,
    is_fastembed_model_cached,
)
from app.rag.retrievers.hybrid import fetch_scoped_study_chunks, hybrid_retrieve
from app.rag.vector_store import QdrantLocalAdapter
from app.schemas.chat import (
    AttachmentOut,
    CitationOut,
    ConversationCreate,
    ConversationDetailOut,
    ConversationOut,
    ConversationUpdate,
    FetchModelsPreviewRequest,
    MessageOut,
    MessageRefItem,
    ProviderCreate,
    ProviderModelsResult,
    ProviderOut,
    ProviderRoutingSummaryOut,
    ProviderTestResult,
    ProviderUpdate,
    SlotRoutingOut,
)
from app.services.settings_service import (
    get_general_settings,
    get_learner_profile,
    log_activity,
)

logger = logging.getLogger(__name__)


def serialize_provider(p: AIProviderConfig) -> ProviderOut:
    return ProviderOut(
        id=p.id,
        name=p.name,
        provider_type=p.provider_type,
        base_url=p.base_url,
        has_api_key=bool(p.encrypted_api_key),
        api_key_hint=p.api_key_hint,
        chat_model=p.chat_model,
        image_model=p.image_model,
        embedding_model=p.embedding_model,
        temperature=p.temperature,
        max_tokens=p.max_tokens,
        timeout_seconds=p.timeout_seconds,
        is_default_chat=p.is_default_chat,
        is_default_image=p.is_default_image,
        is_default_embedding=p.is_default_embedding,
        is_local=p.is_local,
        is_enabled=p.is_enabled,
        last_status=p.last_status,
        last_error=p.last_error,
        last_tested_at=p.last_tested_at,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


def list_providers(db: Session) -> list[ProviderOut]:
    rows = db.query(AIProviderConfig).order_by(AIProviderConfig.created_at.desc()).all()
    return [serialize_provider(p) for p in rows]


def _validate_outbound_base_url(base_url: str, provider_type: str) -> str:
    """Allows local loopback (Ollama/LM Studio) while blocking non-HTTP(S) schemes and cloud metadata IPs."""
    if provider_type == "local_fastembed":
        return "local://fastembed"
    from urllib.parse import urlsplit

    cleaned = normalize_base_url(base_url)
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() not in ("http", "https") or not host:
        raise ScoreOSError(
            "Provider base URL must start with http:// or https:// and include a valid host.",
            code="invalid_base_url",
            status_code=400,
        )
    if host in ("169.254.169.254", "metadata.google.internal"):
        raise ScoreOSError(
            "Cloud metadata addresses are blocked for provider base URLs.",
            code="blocked_base_url",
            status_code=400,
        )
    return cleaned


def create_provider(db: Session, payload: ProviderCreate, secret_store: SecretStore) -> ProviderOut:
    if payload.is_default_chat:
        db.query(AIProviderConfig).update({AIProviderConfig.is_default_chat: False})
    if payload.is_default_image:
        db.query(AIProviderConfig).update({AIProviderConfig.is_default_image: False})
    if payload.is_default_embedding:
        db.query(AIProviderConfig).update({AIProviderConfig.is_default_embedding: False})

    # Auto-assign defaults smoothly when a slot is currently empty
    has_default_chat = db.query(AIProviderConfig).filter(AIProviderConfig.is_default_chat.is_(True)).count() > 0
    has_default_image = db.query(AIProviderConfig).filter(AIProviderConfig.is_default_image.is_(True)).count() > 0
    has_default_emb = (
        db.query(AIProviderConfig).filter(AIProviderConfig.is_default_embedding.is_(True)).count() > 0
    )

    encrypted = secret_store.encrypt(payload.api_key)
    hint = mask_api_key(payload.api_key) if payload.api_key else None
    is_local = payload.is_local or payload.provider_type in ("ollama", "lm_studio", "local_fastembed")
    base_url = _validate_outbound_base_url(payload.base_url, payload.provider_type)
    emb_model = (
        payload.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL
        if payload.provider_type == "local_fastembed"
        else (payload.embedding_model or None)
    )
    img_model = None if payload.provider_type == "local_fastembed" else (payload.image_model or None)

    row = AIProviderConfig(
        name=payload.name,
        provider_type=payload.provider_type,
        base_url=base_url,
        encrypted_api_key=None if payload.provider_type == "local_fastembed" else encrypted,
        api_key_hint=None if payload.provider_type == "local_fastembed" else hint,
        chat_model=None if payload.provider_type == "local_fastembed" else (payload.chat_model or None),
        image_model=img_model,
        embedding_model=emb_model,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        timeout_seconds=payload.timeout_seconds,
        is_default_chat=False
        if payload.provider_type == "local_fastembed"
        else (payload.is_default_chat or (not has_default_chat and bool(payload.chat_model))),
        is_default_image=False
        if payload.provider_type == "local_fastembed"
        else (payload.is_default_image or (not has_default_image and bool(img_model))),
        is_default_embedding=payload.is_default_embedding or (not has_default_emb and bool(emb_model)),
        is_local=is_local,
        is_enabled=payload.is_enabled,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_provider(row)


def update_provider(
    db: Session,
    provider_id: str,
    payload: ProviderUpdate,
    secret_store: SecretStore,
) -> ProviderOut:
    row = db.query(AIProviderConfig).filter(AIProviderConfig.id == provider_id).first()
    if not row:
        raise NotFoundError("AI provider", provider_id)
    data = payload.model_dump(exclude_unset=True)
    clear_key = data.pop("clear_api_key", False)
    new_key = data.pop("api_key", None)
    if clear_key:
        row.encrypted_api_key = None
        row.api_key_hint = None
    elif new_key is not None and new_key.strip():
        row.encrypted_api_key = secret_store.encrypt(new_key)
        row.api_key_hint = mask_api_key(new_key)

    # A stored key must never follow the provider to a different server.
    if data.get("base_url") and not (new_key and new_key.strip()):
        next_url = _validate_outbound_base_url(data["base_url"], row.provider_type)
        if next_url != normalize_base_url(row.base_url):
            row.encrypted_api_key = None
            row.api_key_hint = None

    for k, v in data.items():
        if k == "base_url" and v:
            v = _validate_outbound_base_url(v, row.provider_type)
        setattr(row, k, v)
    invalidate_image_capability_cache(row.base_url)
    db.commit()
    db.refresh(row)
    return serialize_provider(row)


def set_default_provider(db: Session, provider_id: str, role: str) -> ProviderOut:
    row = db.query(AIProviderConfig).filter(AIProviderConfig.id == provider_id).first()
    if not row:
        raise NotFoundError("AI provider", provider_id)
    if role == "chat":
        if not row.chat_model:
            raise ScoreOSError("Configure a text/chat model on this provider first.", code="missing_chat_model")
        db.query(AIProviderConfig).update({AIProviderConfig.is_default_chat: False})
        row.is_default_chat = True
    elif role == "image":
        if not row.image_model:
            raise ScoreOSError("Configure an image/vision model on this provider first.", code="missing_image_model")
        db.query(AIProviderConfig).update({AIProviderConfig.is_default_image: False})
        row.is_default_image = True
    else:
        if not row.embedding_model:
            raise ScoreOSError(
                "Configure an embedding model on this provider first.", code="missing_embedding_model"
            )
        db.query(AIProviderConfig).update({AIProviderConfig.is_default_embedding: False})
        row.is_default_embedding = True
    db.commit()
    db.refresh(row)
    return serialize_provider(row)


def delete_provider(db: Session, provider_id: str) -> None:
    row = db.query(AIProviderConfig).filter(AIProviderConfig.id == provider_id).first()
    if not row:
        raise NotFoundError("AI provider", provider_id)
    invalidate_image_capability_cache(row.base_url)
    db.delete(row)
    db.commit()


def ensure_local_embedding_provider(db: Session) -> AIProviderConfig | None:
    """Seeds the built-in 100% local FastEmbed provider if installed and not yet registered."""
    if not is_fastembed_available():
        return None
    existing = (
        db.query(AIProviderConfig)
        .filter(AIProviderConfig.provider_type == "local_fastembed")
        .first()
    )
    if existing:
        return existing
    has_default_emb = (
        db.query(AIProviderConfig)
        .filter(AIProviderConfig.is_default_embedding.is_(True), AIProviderConfig.is_enabled.is_(True))
        .count()
        > 0
    )
    row = AIProviderConfig(
        name="Local Offline Embeddings",
        provider_type="local_fastembed",
        base_url="local://fastembed",
        encrypted_api_key=None,
        api_key_hint=None,
        chat_model=None,
        embedding_model=DEFAULT_LOCAL_EMBEDDING_MODEL,
        temperature=0.0,
        max_tokens=512,
        timeout_seconds=60,
        is_default_chat=False,
        is_default_embedding=not has_default_emb,
        is_local=True,
        is_enabled=True,
        last_status="untested",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def test_provider(
    db: Session,
    provider_id: str,
    secret_store: SecretStore,
    settings: Settings | None = None,
) -> ProviderTestResult:
    row = db.query(AIProviderConfig).filter(AIProviderConfig.id == provider_id).first()
    if not row:
        raise NotFoundError("AI provider", provider_id)
    if row.provider_type == "local_fastembed":
        import asyncio
        import time
        from pathlib import Path

        t0 = time.perf_counter()
        try:
            cache_dir = (
                settings.indexes_dir / "models" / "fastembed"
                if settings is not None
                else Path(__file__).resolve().parents[3] / "data" / "indexes" / "models" / "fastembed"
            )
            emb = await asyncio.to_thread(
                embed_texts_local,
                ["ScoreOS local embedding health check"],
                model=row.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL,
                cache_dir=cache_dir,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            row.last_status = "connected"
            row.last_error = None
            row.last_tested_at = datetime.now(timezone.utc)
            db.commit()
            return ProviderTestResult(
                ok=True,
                status="connected",
                message=f"Local ONNX model '{emb.model}' ready ({emb.dimension}-dim vectors, 100% offline)",
                latency_ms=ms,
                models_found=1,
                chat_ok=None,
                embedding_ok=True,
            )
        except Exception as exc:
            row.last_status = "error"
            row.last_error = str(exc)
            row.last_tested_at = datetime.now(timezone.utc)
            db.commit()
            return ProviderTestResult(
                ok=False,
                status="error",
                message=str(exc),
                latency_ms=int((time.perf_counter() - t0) * 1000),
                models_found=0,
                chat_ok=None,
                embedding_ok=False,
            )

    api_key = secret_store.decrypt(row.encrypted_api_key)
    test_timeout = (
        min(max(row.timeout_seconds, 90), 120)
        if row.is_local or row.provider_type in ("ollama", "lm_studio")
        else min(row.timeout_seconds, 30)
    )
    res = await test_connection(
        base_url=row.base_url,
        api_key=api_key,
        provider_type=row.provider_type,
        chat_model=row.chat_model,
        embedding_model=row.embedding_model,
        timeout_seconds=test_timeout,
    )
    if row.image_model:
        import asyncio

        cap = await asyncio.to_thread(
            check_model_image_capability,
            base_url=row.base_url,
            api_key=api_key,
            model=row.image_model,
            provider_type=row.provider_type,
            timeout_seconds=min(float(test_timeout), 15.0),
            force_refresh=True,
        )
        res["image_ok"] = cap.capable
        if cap.capable is True:
            res["message"] = f"{res['message']} · Vision '{row.image_model}' supports images ({cap.reason})"
        elif cap.capable is False:
            res["ok"] = False
            res["status"] = "error"
            res["message"] = (
                f"{res['message']} · Vision model '{row.image_model}' does NOT support images ({cap.reason})"
            )
        else:
            res["message"] = f"{res['message']} · Vision capability unverified ({cap.reason})"
    row.last_status = res["status"]
    row.last_error = None if res["ok"] else res["message"]
    row.last_tested_at = datetime.now(timezone.utc)
    db.commit()
    return ProviderTestResult(**res)


async def fetch_provider_models(
    db: Session,
    provider_id: str,
    secret_store: SecretStore,
) -> ProviderModelsResult:
    row = db.query(AIProviderConfig).filter(AIProviderConfig.id == provider_id).first()
    if not row:
        raise NotFoundError("AI provider", provider_id)
    api_key = secret_store.decrypt(row.encrypted_api_key)
    try:
        models = await list_models(
            base_url=row.base_url,
            api_key=api_key,
            provider_type=row.provider_type,
            timeout_seconds=min(row.timeout_seconds, 25),
        )
        return ProviderModelsResult(models=models)
    except AIProviderError as exc:
        return ProviderModelsResult(models=[], error=str(exc))


def get_active_chat_provider(db: Session) -> AIProviderConfig | None:
    return (
        db.query(AIProviderConfig)
        .filter(
            AIProviderConfig.is_default_chat.is_(True),
            AIProviderConfig.is_enabled.is_(True),
            AIProviderConfig.chat_model.isnot(None),
        )
        .first()
    )


def get_active_image_provider(db: Session) -> AIProviderConfig | None:
    return (
        db.query(AIProviderConfig)
        .filter(
            AIProviderConfig.is_default_image.is_(True),
            AIProviderConfig.is_enabled.is_(True),
            AIProviderConfig.image_model.isnot(None),
        )
        .first()
    )


def get_active_embedding_provider(db: Session) -> AIProviderConfig | None:
    return (
        db.query(AIProviderConfig)
        .filter(
            AIProviderConfig.is_default_embedding.is_(True),
            AIProviderConfig.is_enabled.is_(True),
            AIProviderConfig.embedding_model.isnot(None),
        )
        .first()
    )


def _fallback_key(role: str) -> str:
    if role in ("chat", "text"):
        return "text_provider_id"
    if role == "image":
        return "image_provider_id"
    return "embedding_provider_id"


def get_provider_fallbacks(db: Session) -> dict[str, str | None]:
    from app.models.system import AppSetting

    row = db.query(AppSetting).filter(AppSetting.key == "provider_fallbacks").first()
    data: dict[str, str | None] = {
        "text_provider_id": None,
        "image_provider_id": None,
        "embedding_provider_id": None,
    }
    if row is None:
        return data
    try:
        parsed = json.loads(row.value_json)
        if isinstance(parsed, dict):
            for k in data:
                val = parsed.get(k)
                data[k] = str(val) if val else None
    except Exception:
        pass
    return data


def get_fallback_provider(
    db: Session, role: str, *, exclude_id: str | None = None
) -> AIProviderConfig | None:
    fallbacks = get_provider_fallbacks(db)
    fb_id = fallbacks.get(_fallback_key(role))
    if not fb_id or fb_id == exclude_id:
        return None
    q = db.query(AIProviderConfig).filter(
        AIProviderConfig.id == fb_id,
        AIProviderConfig.is_enabled.is_(True),
    )
    if role in ("chat", "text"):
        q = q.filter(AIProviderConfig.chat_model.isnot(None))
    elif role == "image":
        q = q.filter(AIProviderConfig.image_model.isnot(None))
    else:
        q = q.filter(AIProviderConfig.embedding_model.isnot(None))
    return q.first()


def set_provider_fallback(
    db: Session, role: str, provider_id: str | None, settings: Settings
) -> ProviderRoutingSummaryOut:
    from app.models.system import AppSetting

    if provider_id:
        row = db.query(AIProviderConfig).filter(AIProviderConfig.id == provider_id).first()
        if not row:
            raise NotFoundError("AI provider", provider_id)
        if role in ("chat", "text") and not row.chat_model:
            raise ScoreOSError("Configure a text/chat model on this fallback provider first.", code="missing_chat_model")
        if role == "image" and not row.image_model:
            raise ScoreOSError("Configure an image/vision model on this fallback provider first.", code="missing_image_model")
        if role == "embedding" and not row.embedding_model:
            raise ScoreOSError("Configure an embedding model on this fallback provider first.", code="missing_embedding_model")

    current = get_provider_fallbacks(db)
    current[_fallback_key(role)] = provider_id or None
    setting = db.query(AppSetting).filter(AppSetting.key == "provider_fallbacks").first()
    if setting is None:
        db.add(AppSetting(key="provider_fallbacks", value_json=json.dumps(current)))
    else:
        setting.value_json = json.dumps(current)
    db.commit()
    return get_active_routing(db, settings)


def get_active_routing(db: Session, settings: Settings) -> ProviderRoutingSummaryOut:
    chat_p = get_active_chat_provider(db)
    img_p = get_active_image_provider(db)
    emb_p = get_active_embedding_provider(db)
    fb_chat = get_fallback_provider(db, "chat", exclude_id=chat_p.id if chat_p else None)
    fb_img = get_fallback_provider(db, "image", exclude_id=img_p.id if img_p else None)
    fb_emb = get_fallback_provider(db, "embedding", exclude_id=emb_p.id if emb_p else None)
    local_emb_avail = is_fastembed_available()
    local_emb_cached = is_fastembed_model_cached(settings.indexes_dir / "models" / "fastembed")

    text_slot = SlotRoutingOut(
        role="text",
        provider_id=chat_p.id if chat_p else None,
        provider_name=chat_p.name if chat_p else None,
        model=chat_p.chat_model if chat_p else None,
        is_local=bool(chat_p.is_local) if chat_p else False,
        fallback_label=f"Fallback: {fb_chat.name} · {fb_chat.chat_model}" if fb_chat else None,
        fallback_provider_id=fb_chat.id if fb_chat else None,
        fallback_provider_name=fb_chat.name if fb_chat else None,
        fallback_model=fb_chat.chat_model if fb_chat else None,
        status="configured" if chat_p else "unconfigured",
    )

    if img_p:
        image_slot = SlotRoutingOut(
            role="image",
            provider_id=img_p.id,
            provider_name=img_p.name,
            model=img_p.image_model,
            is_local=bool(img_p.is_local),
            fallback_label=(
                f"Fallback: {fb_img.name} · {fb_img.image_model} (then direct text)"
                if fb_img
                else "Vision AI with automatic text extraction fallback"
            ),
            fallback_provider_id=fb_img.id if fb_img else None,
            fallback_provider_name=fb_img.name if fb_img else None,
            fallback_model=fb_img.image_model if fb_img else None,
            status="configured",
        )
    elif chat_p:
        image_slot = SlotRoutingOut(
            role="image",
            provider_id=chat_p.id,
            provider_name=chat_p.name,
            model=chat_p.chat_model,
            is_local=bool(chat_p.is_local),
            fallback_label="Using Text provider for images",
            fallback_provider_id=fb_img.id if fb_img else None,
            fallback_provider_name=fb_img.name if fb_img else None,
            fallback_model=fb_img.image_model if fb_img else None,
            status="fallback_to_text",
        )
    else:
        image_slot = SlotRoutingOut(
            role="image",
            fallback_label="Text extraction fallback active for PDF, Office & CSV/XLSX",
            fallback_provider_id=fb_img.id if fb_img else None,
            fallback_provider_name=fb_img.name if fb_img else None,
            fallback_model=fb_img.image_model if fb_img else None,
            status="unconfigured",
        )

    emb_fallback = (
        f"Fallback: {fb_emb.name} · {fb_emb.embedding_model}"
        if fb_emb
        else (
            f"Local fallback: {DEFAULT_LOCAL_EMBEDDING_MODEL} (cached)"
            if local_emb_cached
            else ("Local FastEmbed available (opt-in)" if local_emb_avail else "FTS5 keyword only")
        )
    )
    if emb_p:
        emb_slot = SlotRoutingOut(
            role="embedding",
            provider_id=emb_p.id,
            provider_name=emb_p.name,
            model=emb_p.embedding_model,
            is_local=bool(emb_p.is_local),
            fallback_label=emb_fallback if emb_p.provider_type != "local_fastembed" or fb_emb else "100% offline ONNX",
            fallback_provider_id=fb_emb.id if fb_emb else None,
            fallback_provider_name=fb_emb.name if fb_emb else None,
            fallback_model=fb_emb.embedding_model if fb_emb else None,
            status="configured",
        )
    elif local_emb_cached:
        emb_slot = SlotRoutingOut(
            role="embedding",
            provider_name="Local Offline Cache",
            model=DEFAULT_LOCAL_EMBEDDING_MODEL,
            is_local=True,
            fallback_label=emb_fallback,
            fallback_provider_id=fb_emb.id if fb_emb else None,
            fallback_provider_name=fb_emb.name if fb_emb else None,
            fallback_model=fb_emb.embedding_model if fb_emb else None,
            status="local_fallback",
        )
    else:
        emb_slot = SlotRoutingOut(
            role="embedding",
            fallback_label=emb_fallback,
            fallback_provider_id=fb_emb.id if fb_emb else None,
            fallback_provider_name=fb_emb.name if fb_emb else None,
            fallback_model=fb_emb.embedding_model if fb_emb else None,
            status="unconfigured",
        )

    return ProviderRoutingSummaryOut(
        text=text_slot,
        image=image_slot,
        embedding=emb_slot,
        local_embedding_available=local_emb_avail,
        local_embedding_cached=local_emb_cached,
        local_embedding_model=DEFAULT_LOCAL_EMBEDDING_MODEL,
    )


def _serialize_message(m: Message) -> MessageOut:
    refs: list[MessageRefItem] = []
    if m.refs_json:
        try:
            raw_meta = json.loads(m.refs_json)
            if isinstance(raw_meta, dict):
                for r in raw_meta.get("refs") or []:
                    refs.append(MessageRefItem(**r))
        except Exception:
            pass
    return MessageOut(
        id=m.id,
        conversation_id=m.conversation_id,
        role=m.role,
        content=m.content,
        retrieval_mode=m.retrieval_mode,
        retrieval_count=m.retrieval_count,
        model_used=m.model_used,
        provider_name=m.provider_name,
        insufficient_context=m.insufficient_context,
        error_message=m.error_message,
        duration_ms=m.duration_ms,
        citations=[CitationOut.model_validate(c) for c in m.citations],
        attachments=[
            AttachmentOut(
                id=a.id,
                filename=a.filename,
                mime_type=a.mime_type,
                is_image=a.is_image,
                url=f"/api/v1/chat/attachments/{a.id}/file",
            )
            for a in m.attachments
        ],
        refs=refs,
        created_at=m.created_at,
    )


async def fetch_provider_models_preview(
    db: Session,
    payload: FetchModelsPreviewRequest,
    secret_store: SecretStore,
) -> ProviderModelsResult:
    existing: AIProviderConfig | None = None
    if payload.provider_id:
        existing = db.query(AIProviderConfig).filter(AIProviderConfig.id == payload.provider_id).first()

    provider_type = payload.provider_type or (existing.provider_type if existing else "openai_compatible")
    if provider_type == "local_fastembed":
        return ProviderModelsResult(models=[DEFAULT_LOCAL_EMBEDDING_MODEL])

    api_key = payload.api_key.strip() if payload.api_key and payload.api_key.strip() else None
    typed_url = (payload.base_url or "").strip()
    same_server = existing is not None and (
        not typed_url or normalize_base_url(typed_url) == normalize_base_url(existing.base_url)
    )
    if not api_key and same_server:
        api_key = secret_store.decrypt(existing.encrypted_api_key)

    raw_url = typed_url or (existing.base_url if existing else "")
    if not raw_url:
        return ProviderModelsResult(models=[], error="Base URL is required to fetch models.")
    try:
        clean_url = _validate_outbound_base_url(raw_url, provider_type)
    except ScoreOSError as exc:
        return ProviderModelsResult(models=[], error=exc.message)
    try:
        models = await list_models(
            base_url=clean_url,
            api_key=api_key,
            provider_type=provider_type,
            timeout_seconds=25,
        )
        return ProviderModelsResult(models=models)
    except AIProviderError as exc:
        return ProviderModelsResult(models=[], error=str(exc))


def cleanup_empty_conversations(db: Session, older_than_minutes: int = 30) -> int:
    """Deletes unpinned empty (0-message) conversations idle longer than ``older_than_minutes``."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)
    candidates = (
        db.query(Conversation)
        .filter(Conversation.is_pinned.is_(False), Conversation.updated_at < cutoff)
        .all()
    )
    removed = 0
    for c in candidates:
        count = db.query(Message).filter(Message.conversation_id == c.id).count()
        if count == 0:
            db.delete(c)
            removed += 1
    if removed:
        db.commit()
    return removed


def _serialize_conversation(db: Session, c: Conversation) -> ConversationOut:
    sname = db.query(Subject.name).filter(Subject.id == c.subject_id).scalar() if c.subject_id else None
    unit_row = (
        db.query(SyllabusUnit.unit_number, SyllabusUnit.title)
        .filter(SyllabusUnit.id == c.unit_id)
        .first()
        if c.unit_id
        else None
    )
    utitle = f"Unit {unit_row[0]}: {unit_row[1]}" if unit_row else None
    ttitle = (
        db.query(SyllabusTopic.title).filter(SyllabusTopic.id == c.topic_id).scalar()
        if c.topic_id
        else None
    )
    msg_count = db.query(Message).filter(Message.conversation_id == c.id).count()
    return ConversationOut(
        id=c.id,
        title=c.title,
        scope_type=c.scope_type,
        subject_id=c.subject_id,
        subject_name=sname,
        unit_id=c.unit_id,
        unit_title=utitle,
        topic_id=c.topic_id,
        topic_title=ttitle,
        is_pinned=bool(c.is_pinned),
        teaching_mode=getattr(c, "teaching_mode", "auto") or "auto",
        session_language=getattr(c, "session_language", None),
        summary_text=c.summary_text,
        summary_msg_count=int(c.summary_msg_count or 0),
        message_count=msg_count,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


def list_conversations(db: Session, subject_id: str | None = None) -> list[ConversationOut]:
    cleanup_empty_conversations(db, older_than_minutes=30)
    q = db.query(Conversation)
    if subject_id:
        q = q.filter(Conversation.subject_id == subject_id)
    rows = q.order_by(desc(Conversation.is_pinned), desc(Conversation.updated_at)).all()
    return [_serialize_conversation(db, c) for c in rows]


def create_conversation(db: Session, payload: ConversationCreate) -> ConversationOut:
    conv = Conversation(
        title=payload.title,
        scope_type=payload.scope_type,
        subject_id=payload.subject_id,
        unit_id=payload.unit_id,
        topic_id=payload.topic_id,
        teaching_mode=payload.teaching_mode or "auto",
        session_language=payload.session_language,
    )
    db.add(conv)
    db.flush()
    log_activity(
        db,
        event_type="chat_started",
        entity_type="conversation",
        entity_id=conv.id,
        subject_id=conv.subject_id,
        title=f"Started study session: {conv.title}",
    )
    db.commit()
    db.refresh(conv)
    return _serialize_conversation(db, conv)


def get_conversation_detail(db: Session, conversation_id: str) -> ConversationDetailOut:
    from app.models.adaptive import KnowledgeGap
    from app.services.adaptive_service import _compute_exam_hint

    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise NotFoundError("Conversation", conversation_id)
    base = _serialize_conversation(db, conv)
    profile = get_learner_profile(db)
    subj = db.query(Subject).filter(Subject.id == conv.subject_id).first() if conv.subject_id else None
    exam_hint = _compute_exam_hint(subj, bool(getattr(profile, "auto_exam_urgency", True)))
    gap_q = db.query(KnowledgeGap).filter(
        KnowledgeGap.status.in_(["open", "improving"]),
        KnowledgeGap.gap_type == "understanding",
    )
    if conv.subject_id:
        gap_q = gap_q.filter(KnowledgeGap.subject_id == conv.subject_id)
    return ConversationDetailOut(
        **base.model_dump(),
        messages=[_serialize_message(m) for m in conv.messages],
        exam_hint=exam_hint,
        open_gaps_count=gap_q.count(),
    )


def update_conversation(
    db: Session, conversation_id: str, payload: ConversationUpdate
) -> ConversationOut:
    from app.services.adaptive_service import record_learning_signal

    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise NotFoundError("Conversation", conversation_id)
    patch = payload.model_dump(exclude_unset=True)
    prev_mode = getattr(conv, "teaching_mode", "auto")
    prev_lang = getattr(conv, "session_language", None)
    for k, v in patch.items():
        setattr(conv, k, v)
    db.commit()
    if "teaching_mode" in patch and patch["teaching_mode"] and patch["teaching_mode"] != prev_mode:
        record_learning_signal(
            db,
            signal_type="mode_switch",
            subject_id=conv.subject_id,
            topic_id=conv.topic_id,
            conversation_id=conv.id,
            value={"mode": patch["teaching_mode"]},
            commit=True,
        )
    if "session_language" in patch and patch["session_language"] and patch["session_language"] != prev_lang:
        record_learning_signal(
            db,
            signal_type="language_switch",
            subject_id=conv.subject_id,
            topic_id=conv.topic_id,
            conversation_id=conv.id,
            value={"language": patch["session_language"]},
            commit=True,
        )
    db.refresh(conv)
    return _serialize_conversation(db, conv)


def delete_conversation(db: Session, conversation_id: str) -> None:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise NotFoundError("Conversation", conversation_id)
    db.delete(conv)
    db.commit()


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


_FOLLOWUP_TOKENS = {
    "it", "this", "that", "these", "those", "them", "more", "again", "same",
    "above", "next", "example", "examples", "harder", "simpler", "easier",
    "step", "steps", "why", "how", "explain", "elaborate", "continue",
    "left", "remaining", "rest", "part", "retry", "dobara", "aage", "baki",
}

_RETRY_RE_TOKENS = {"try again", "retry", "try once more", "dobara", "again"}

_INTENT_FTS_EXPANSIONS: dict[str, str] = {
    "numerical": "example calculate find given solution wavelength energy velocity",
    "formulas": "formula equation expression law principle",
    "derivation": "derive expression proof theorem therefore hence",
    "exam_important": "important definition principle experiment law",
}


def _classify_study_intent(user_text: str) -> str | None:
    """Zero-cost academic intent classifier for scoped chats (never masks off-topic questions!)."""
    low = (user_text or "").strip().lower()
    clean = " ".join(w.strip(".,?!:;()[]\"'") for w in low.split() if w.strip())
    if not clean:
        return None
    words = clean.split()

    if any(k in clean for k in ("numerical", "numericals", "solve problem", "practice problem", "solved example", "calculation", "calculations")):
        return "numerical"
    if any(k in clean for k in ("formula", "formulas", "equation sheet", "all equations", "key equations")):
        return "formulas"
    if any(k in clean for k in ("derivation", "derivations", "all proofs", "derive the")):
        return "derivation"
    if any(k in clean for k in ("next", "continue", "remaining", "left teaching", "rest of", "aage badho", "baki")):
        if len(words) <= 9:
            return "continue_next"
    if clean in ("start", "begin", "let's start", "lets start", "teach", "teach me", "shuru", "chalo", "overview", "summarize", "summary", "revise", "revision", "quick revision", "important", "important topics", "most important"):
        return "start_overview"
    if len(words) <= 6 and any(k in words for k in ("start", "begin", "summarize", "summary", "overview", "revision", "revise", "important")):
        return "exam_important" if "important" in words else "start_overview"
    return None


def _extract_numbered_option(assistant_text: str, choice_num: int) -> str | None:
    """Matches e.g. user replying '1' to an assistant list containing '1. Core Definitions & Principles'."""
    import re

    pattern = re.compile(rf"^\s*(?:[-*]\s*)?\*?\*?{choice_num}[.):]\*?\*?\s+(.+)$", re.MULTILINE)
    m = pattern.search(assistant_text or "")
    if m:
        return m.group(1).strip().strip("*_")[:180]
    return None


def _last_cited_pages_by_doc(db: Session, conversation_id: str) -> dict[str, int]:
    last_asst = (
        db.query(Message)
        .filter(
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
            Message.retrieval_count > 0,
        )
        .order_by(desc(Message.created_at))
        .first()
    )
    if not last_asst:
        return {}
    by_doc: dict[str, int] = {}
    for cit in last_asst.citations:
        if cit.document_id and cit.page_number:
            prev = by_doc.get(cit.document_id, 0)
            if cit.page_number > prev:
                by_doc[cit.document_id] = cit.page_number
    return by_doc


def _build_contextual_retrieval_query(
    db: Session,
    *,
    conversation_id: str,
    exclude_message_id: str,
    user_text: str,
    scope_label: str | None = None,
) -> str:
    """Zero-cost contextual query builder handling retries, choice numbers ('1'), and follow-ups."""
    cleaned = (user_text or "").strip()
    if not cleaned:
        return scope_label or ""
    low = cleaned.lower().strip(".,?! ")

    # 1. User replying with a bare option number ("1", "2", "option 1") -> resolve from last assistant message!
    import re

    opt_m = re.match(r"^(?:option\s+|no\.?\s*)?([1-9])$", low)
    if opt_m:
        last_asst = (
            db.query(Message.content)
            .filter(Message.conversation_id == conversation_id, Message.role == "assistant")
            .order_by(desc(Message.created_at))
            .first()
        )
        if last_asst and last_asst[0]:
            resolved = _extract_numbered_option(last_asst[0], int(opt_m.group(1)))
            if resolved:
                return f"{resolved} {scope_label or ''}".strip()

    # 2. Retry turns ("try again", "retry") -> reuse last substantive user query!
    if low in _RETRY_RE_TOKENS:
        prior_users = (
            db.query(Message.content)
            .filter(
                Message.conversation_id == conversation_id,
                Message.role == "user",
                Message.id != exclude_message_id,
            )
            .order_by(desc(Message.created_at))
            .limit(5)
            .all()
        )
        for (txt,) in prior_users:
            if txt and txt.strip().lower().strip(".,?! ") not in _RETRY_RE_TOKENS:
                return f"{txt.strip()[:220]} {scope_label or ''}".strip()

    # 3. Short follow-ups ("next", "more examples of it", "remaining") -> pull previous prompt + scope label
    words = [w.strip(".,?!:;()[]\"'").lower() for w in cleaned.split() if w.strip()]
    is_followup = (len(words) <= 7 and any(w in _FOLLOWUP_TOKENS for w in words)) or len(words) <= 3
    if not is_followup:
        return cleaned

    parts = [cleaned]
    if scope_label and scope_label.lower() not in low:
        parts.append(scope_label)

    prev_user = (
        db.query(Message.content)
        .filter(
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.id != exclude_message_id,
        )
        .order_by(desc(Message.created_at))
        .first()
    )
    if prev_user and prev_user[0]:
        prev_snippet = prev_user[0].strip().splitlines()[0][:160]
        if prev_snippet and prev_snippet.lower() not in low and prev_snippet.lower().strip(".,?! ") not in _RETRY_RE_TOKENS:
            parts.insert(0, prev_snippet)
    return " ".join(parts).strip()


def _detect_syllabus_gap(
    db: Session,
    *,
    subject_id: str | None,
    unit_id: str | None,
    topic_id: str | None,
    user_text: str,
) -> dict[str, str | None] | None:
    """Checks whether the student's question refers to a syllabus topic in the active subject."""
    if not subject_id:
        return None
    from app.database.fts import extract_query_terms

    if topic_id:
        t = db.query(SyllabusTopic).filter(SyllabusTopic.id == topic_id).first()
        if t:
            u = db.query(SyllabusUnit).filter(SyllabusUnit.id == t.unit_id).first()
            s_name = db.query(Subject.name).filter(Subject.id == subject_id).scalar()
            return {
                "topic_id": t.id,
                "topic_title": t.title,
                "unit_id": u.id if u else None,
                "unit_title": f"Unit {u.unit_number}: {u.title}" if u else None,
                "subject_name": s_name,
            }

    q_terms = {term.lower() for term in extract_query_terms(user_text)}
    if not q_terms:
        return None
    q_low = user_text.strip().lower()

    topic_query = db.query(SyllabusTopic, SyllabusUnit).join(
        SyllabusUnit, SyllabusUnit.id == SyllabusTopic.unit_id
    ).filter(SyllabusTopic.subject_id == subject_id)
    if unit_id:
        topic_query = topic_query.filter(SyllabusTopic.unit_id == unit_id)

    best_match: tuple[float, SyllabusTopic, SyllabusUnit] | None = None
    for topic, unit in topic_query.all():
        title_low = topic.title.strip().lower()
        t_terms = {term.lower() for term in extract_query_terms(topic.title)}
        if not t_terms:
            continue
        if title_low in q_low:
            score = 1.0
        else:
            overlap = len(q_terms & t_terms)
            score = overlap / len(t_terms)
        if score >= 0.5 and (best_match is None or score > best_match[0]):
            best_match = (score, topic, unit)

    if best_match is None:
        return None
    _, t, u = best_match
    s_name = db.query(Subject.name).filter(Subject.id == subject_id).scalar()
    return {
        "topic_id": t.id,
        "topic_title": t.title,
        "unit_id": u.id,
        "unit_title": f"Unit {u.unit_number}: {u.title}",
        "subject_name": s_name,
    }


_VERBATIM_WINDOW = 4
_MAX_VERBATIM_HISTORY_CHARS = 5200  # ~1,300 tokens max for recent turns


def _trim_history_message(role: str, content: str, max_chars: int) -> str:
    text = (content or "").strip()
    if len(text) <= max_chars:
        return text
    if role == "user":
        return text[:max_chars] + "…"
    # Keep head (core definition/intro) and tail (equations/summary/conclusions)
    head = int(max_chars * 0.65)
    tail = max_chars - head - 6
    return text[:head].rstrip() + "\n…\n" + text[-tail:].lstrip()


def _extractive_memory_summary(previous_summary: str | None, aged_messages: list[Message]) -> str:
    bullets: list[str] = []
    if previous_summary and previous_summary.strip():
        bullets.extend(
            line.strip()
            for line in previous_summary.splitlines()
            if line.strip()
        )
    for m in aged_messages:
        speaker = "U" if m.role == "user" else "A"
        first_line = " ".join((m.content or "").strip().split())[:130]
        if first_line:
            bullets.append(f"- {speaker}: {first_line}{'…' if len((m.content or '').strip()) > 130 else ''}")
    # Keep summary tightly bounded (max 10 concise bullets, ~180 tokens)
    return "\n".join(bullets[-10:])


async def _maybe_compact_conversation_memory(
    db: Session,
    *,
    conv: Conversation,
    all_prior_messages: list[Message],
    provider: AIProviderConfig | None,
    model: str | None,
    secret_store: SecretStore,
) -> tuple[str | None, list[Message]]:
    """Keeps the last 8 turns verbatim and rolls older turns into a compact memory summary."""
    if len(all_prior_messages) <= _VERBATIM_WINDOW:
        return conv.summary_text, all_prior_messages

    older = all_prior_messages[:-_VERBATIM_WINDOW]
    recent = all_prior_messages[-_VERBATIM_WINDOW:]
    covered = int(conv.summary_msg_count or 0)
    if len(older) < covered + 2 and conv.summary_text:
        return conv.summary_text, recent

    newly_aged = older[covered:]
    if not newly_aged:
        return conv.summary_text, recent

    # Keep the last 4 turns verbatim; compact older messages locally at zero LLM token cost!
    summary = _extractive_memory_summary(conv.summary_text, newly_aged)
    conv.summary_text = summary.strip()[:1400]
    conv.summary_msg_count = len(older)
    db.commit()
    return conv.summary_text, recent


async def stream_conversation_turn(
    db: Session,
    *,
    conversation_id: str,
    user_text: str,
    attachments: list[tuple[str, str | None, bytes]] | None,
    settings: Settings,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
    is_regenerate: bool = False,
    reasoning_mode: str = "fast",
    allow_general_knowledge: bool = False,
    mention_document_ids: list[str] | None = None,
    uploaded_document_ids: list[str] | None = None,
    mention_subject_ids: list[str] | None = None,
    mention_unit_ids: list[str] | None = None,
    mention_topic_ids: list[str] | None = None,
) -> AsyncIterator[str]:
    """Runs hybrid RAG retrieval + streams OpenAI-compatible completion tokens as SSE."""
    t_turn_start = time.monotonic()
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        yield _sse_event("error", {"message": "Conversation not found."})
        return

    saved_attachments: list[MessageAttachment] = []
    if is_regenerate or allow_general_knowledge:
        # Remove any pending syllabus-gap prompt card when user answers "Yes, teach it"
        if allow_general_knowledge and not is_regenerate:
            last_gap = (
                db.query(Message)
                .filter(
                    Message.conversation_id == conv.id,
                    Message.role == "assistant",
                    Message.error_message == "syllabus_gap_pending",
                )
                .order_by(desc(Message.created_at))
                .first()
            )
            if last_gap is not None:
                db.delete(last_gap)
                db.commit()
                last_user = (
                    db.query(Message)
                    .filter(Message.conversation_id == conv.id, Message.role == "user")
                    .order_by(desc(Message.created_at))
                    .first()
                )
                if last_user is not None:
                    user_msg = last_user
                    user_text = user_text.strip() or last_user.content
                    saved_attachments = list(last_user.attachments)
                else:
                    user_msg = Message(conversation_id=conv.id, role="user", content=user_text.strip() or "(Question)")
                    db.add(user_msg)
                    db.commit()
                    db.refresh(user_msg)
            else:
                user_msg = Message(conversation_id=conv.id, role="user", content=user_text.strip() or "(Question)")
                db.add(user_msg)
                db.commit()
                db.refresh(user_msg)
        else:
            last_user = (
                db.query(Message)
                .filter(Message.conversation_id == conv.id, Message.role == "user")
                .order_by(desc(Message.created_at))
                .first()
            )
            if not last_user:
                yield _sse_event("error", {"message": "No previous prompt to regenerate."})
                return
            # Remove trailing assistant message(s) after the last user message
            db.query(Message).filter(
                Message.conversation_id == conv.id,
                Message.role == "assistant",
                Message.created_at >= last_user.created_at,
            ).delete()
            db.commit()
            user_msg = last_user
            user_text = last_user.content
            saved_attachments = list(last_user.attachments)
    else:
        if not user_text.strip() and not attachments:
            yield _sse_event("error", {"message": "Please enter a question or attach a file."})
            return
        user_msg = Message(
            conversation_id=conv.id,
            role="user",
            content=user_text.strip() or "(See attached material)",
        )
        db.add(user_msg)
        db.flush()

        # Auto-title new conversations from the first user prompt
        if conv.title in ("New Study Session", "New conversation"):
            snippet = (user_text.strip() or "Attachment study").splitlines()[0][:64]
            conv.title = snippet + ("…" if len(user_text.strip()) > 64 else "")

        if attachments:
            attach_dir = settings.uploads_dir / "chat_attachments" / conv.id
            attach_dir.mkdir(parents=True, exist_ok=True)
            for raw_filename, declared_mime, content in attachments:
                safe_name, ext, mime_type, _ = validate_upload(
                    raw_filename or "attachment",
                    content,
                    min(settings.max_upload_bytes, 25 * 1024 * 1024),
                    declared_mime=declared_mime,
                )
                dest = attach_dir / f"{user_msg.id}_{safe_name}"
                dest.write_bytes(content)
                rel = dest.relative_to(settings.data_dir).as_posix()
                is_img = ext in IMAGE_EXTENSIONS
                extracted_text: str | None = None
                if not is_img:
                    try:
                        parsed = parse_document(
                            file_path=dest,
                            file_ext=ext,
                            document_id=f"attach_{user_msg.id}",
                            data_dir=settings.data_dir,
                            assets_dir=settings.extracted_assets_dir,
                        )
                        extracted_text = "\n\n".join(
                            p.text_content for p in parsed.pages if p.text_content
                        )[:12000]
                    except Exception as exc:
                        logger.warning("Attachment extraction failed for %s: %s", safe_name, exc)
                att = MessageAttachment(
                    message_id=user_msg.id,
                    filename=safe_name,
                    mime_type=mime_type,
                    stored_path=rel,
                    extracted_text=extracted_text,
                    is_image=is_img,
                )
                db.add(att)
                saved_attachments.append(att)

        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(user_msg)

    # Resolve & persist @-mentions and uploaded Library documents on the user message
    from app.models.document import Document, DocumentChunk

    uploaded_set = set(uploaded_document_ids or [])
    target_doc_ids = list(dict.fromkeys([*(uploaded_document_ids or []), *(mention_document_ids or [])]))
    target_subj_ids = list(dict.fromkeys(mention_subject_ids or []))
    target_unit_ids = list(dict.fromkeys(mention_unit_ids or []))
    target_topic_ids = list(dict.fromkeys(mention_topic_ids or []))

    mentioned_labels: list[str] = []
    persisted_refs: list[dict[str, Any]] = []
    if target_doc_ids:
        for did, fname, fext in (
            db.query(Document.id, Document.original_filename, Document.file_ext)
            .filter(Document.id.in_(target_doc_ids))
            .all()
        ):
            mentioned_labels.append(fname)
            persisted_refs.append(
                {
                    "kind": "document",
                    "id": did,
                    "label": fname,
                    "origin": "uploaded" if did in uploaded_set else "tagged",
                    "meta": (fext or "").upper() or None,
                    "href": f"/library?doc={did}",
                }
            )
    if target_subj_ids:
        for sid, sname in db.query(Subject.id, Subject.name).filter(Subject.id.in_(target_subj_ids)).all():
            mentioned_labels.append(sname)
            persisted_refs.append(
                {"kind": "subject", "id": sid, "label": sname, "origin": "tagged", "meta": "Subject", "href": f"/workspace/{sid}"}
            )
    if target_unit_ids:
        for uid, num, ut, sid in (
            db.query(SyllabusUnit.id, SyllabusUnit.unit_number, SyllabusUnit.title, SyllabusUnit.subject_id)
            .filter(SyllabusUnit.id.in_(target_unit_ids))
            .all()
        ):
            lbl = f"Unit {num}: {ut}"
            mentioned_labels.append(lbl)
            persisted_refs.append(
                {"kind": "unit", "id": uid, "label": lbl, "origin": "tagged", "meta": "Unit", "href": f"/workspace/{sid}?tab=syllabus"}
            )
    if target_topic_ids:
        for tid, ttitle, sid in (
            db.query(SyllabusTopic.id, SyllabusTopic.title, SyllabusTopic.subject_id)
            .filter(SyllabusTopic.id.in_(target_topic_ids))
            .all()
        ):
            mentioned_labels.append(ttitle)
            persisted_refs.append(
                {"kind": "topic", "id": tid, "label": ttitle, "origin": "tagged", "meta": "Topic", "href": f"/workspace/{sid}?tab=syllabus"}
            )

    if persisted_refs and not is_regenerate:
        user_msg.refs_json = json.dumps({"refs": persisted_refs})
        db.commit()
        db.refresh(user_msg)
    elif is_regenerate and not target_doc_ids and user_msg.refs_json:
        # Preserve original refs when regenerating
        try:
            saved_meta = json.loads(user_msg.refs_json)
            for r in saved_meta.get("refs") or []:
                if r.get("kind") == "document" and r.get("id"):
                    target_doc_ids.append(r["id"])
                    if r.get("label"):
                        mentioned_labels.append(r["label"])
        except Exception:
            pass

    # Determine retrieval scope
    scope_subject_id = (
        target_subj_ids[0]
        if target_subj_ids
        else (conv.subject_id if conv.scope_type in ("subject", "unit", "topic") else None)
    )
    scope_unit_id = (
        target_unit_ids[0]
        if target_unit_ids
        else (conv.unit_id if conv.scope_type in ("unit", "topic") else None)
    )
    scope_topic_id = (
        target_topic_ids[0]
        if target_topic_ids
        else (conv.topic_id if conv.scope_type == "topic" else None)
    )
    subject_name = (
        db.query(Subject.name).filter(Subject.id == conv.subject_id).scalar()
        if conv.subject_id
        else None
    )
    unit_row = (
        db.query(SyllabusUnit.unit_number, SyllabusUnit.title)
        .filter(SyllabusUnit.id == conv.unit_id)
        .first()
        if conv.unit_id
        else None
    )
    unit_title = f"Unit {unit_row[0]}: {unit_row[1]}" if unit_row else None
    topic_title = (
        db.query(SyllabusTopic.title).filter(SyllabusTopic.id == conv.topic_id).scalar()
        if conv.topic_id
        else None
    )

    t_retrieval_start = time.monotonic()
    active_scope_label = topic_title or unit_title or subject_name
    retrieval_query = _build_contextual_retrieval_query(
        db,
        conversation_id=conv.id,
        exclude_message_id=user_msg.id,
        user_text=user_text,
        scope_label=active_scope_label,
    )
    study_intent = _classify_study_intent(retrieval_query) or _classify_study_intent(user_text)
    fts_extra = _INTENT_FTS_EXPANSIONS.get(study_intent or "")
    boost_terms = (
        [t for t in (topic_title or "").split() if len(t) >= 3][:8]
        if topic_title
        else None
    )
    cache_dir = settings.indexes_dir / "models" / "fastembed"
    used_supporting_materials = False

    # Check whether the narrow scope actually has tagged chunks before wasting a round-trip
    has_topic_chunks = bool(
        scope_topic_id
        and db.query(DocumentChunk.id).filter(DocumentChunk.topic_id == scope_topic_id).first()
    )
    has_unit_chunks = bool(
        scope_unit_id
        and db.query(DocumentChunk.id).filter(DocumentChunk.unit_id == scope_unit_id).first()
    )
    eff_topic_filter = scope_topic_id if has_topic_chunks else None
    eff_unit_filter = scope_unit_id if (has_unit_chunks or has_topic_chunks) else None

    if target_doc_ids:
        # Stage 1 (Primary): search specifically inside the uploaded / @-mentioned documents first
        chunks, retrieval_info = await hybrid_retrieve(
            db,
            vector_store=vector_store,
            secret_store=secret_store,
            query=retrieval_query,
            mode="hybrid",
            top_k=settings.rag_top_k,
            document_ids=target_doc_ids,
            fastembed_cache_dir=cache_dir,
            min_relevance_score=settings.rag_min_relevance_score,
            boost_terms=boost_terms,
            fts_extra_query=fts_extra,
        )
        # If query is broad (e.g. "summarize this file") and lexical/vector match returned 0 chunks,
        # pull the first few ordered chunks directly from those targeted documents so the AI reads them!
        if not chunks:
            first_chunks = (
                db.query(DocumentChunk, Document.original_filename, Subject.name)
                .join(Document, Document.id == DocumentChunk.document_id)
                .outerjoin(Subject, Subject.id == DocumentChunk.subject_id)
                .filter(DocumentChunk.document_id.in_(target_doc_ids))
                .order_by(DocumentChunk.page_number, DocumentChunk.chunk_index)
                .limit(min(settings.rag_top_k, 6))
                .all()
            )
            if first_chunks:
                from app.schemas.rag import RetrievalInfo, RetrievedChunkOut
                from app.rag.retrievers.hybrid import _build_excerpt

                chunks = [
                    RetrievedChunkOut(
                        chunk_id=ch.id,
                        document_id=ch.document_id,
                        filename=fn,
                        subject_id=ch.subject_id,
                        subject_name=sn,
                        unit_id=ch.unit_id,
                        topic_id=ch.topic_id,
                        page_number=ch.page_number,
                        section_title=ch.section_title,
                        chunk_type=ch.chunk_type,
                        content=ch.content,
                        excerpt=_build_excerpt(ch.content),
                        score=0.75,
                        source_type="keyword",
                    )
                    for ch, fn, sn in first_chunks
                ]
                retrieval_info = RetrievalInfo(
                    mode_used="fts5_only",
                    semantic_available=retrieval_info.semantic_available,
                    semantic_reason=retrieval_info.semantic_reason,
                    total_candidates=len(chunks),
                    returned_count=len(chunks),
                    low_confidence=False,
                )

        # Stage 2 (Supporting): if primary doc(s) alone don't fully cover the question, refer to other library materials
        if len(chunks) < 3 or retrieval_info.low_confidence:
            sup_chunks, sup_info = await hybrid_retrieve(
                db,
                vector_store=vector_store,
                secret_store=secret_store,
                query=retrieval_query,
                mode="hybrid",
                top_k=max(3, settings.rag_top_k - len(chunks)),
                subject_id=scope_subject_id,
                unit_id=eff_unit_filter,
                topic_id=eff_topic_filter,
                exclude_document_ids=target_doc_ids,
                fastembed_cache_dir=cache_dir,
                min_relevance_score=settings.rag_min_relevance_score,
                boost_terms=boost_terms,
                fts_extra_query=fts_extra,
            )
            if sup_chunks and not sup_info.low_confidence:
                used_supporting_materials = True
                seen_ids = {c.chunk_id for c in chunks}
                chunks = chunks + [c for c in sup_chunks if c.chunk_id not in seen_ids]
                if not chunks or retrieval_info.low_confidence:
                    retrieval_info = sup_info
    else:
        chunks, retrieval_info = await hybrid_retrieve(
            db,
            vector_store=vector_store,
            secret_store=secret_store,
            query=retrieval_query,
            mode="hybrid",
            top_k=settings.rag_top_k,
            subject_id=scope_subject_id,
            unit_id=eff_unit_filter,
            topic_id=eff_topic_filter,
            fastembed_cache_dir=cache_dir,
            min_relevance_score=settings.rag_min_relevance_score,
            boost_terms=boost_terms,
            fts_extra_query=fts_extra,
        )
        # Softly widen from unit → subject so students still get relevant notes across unit boundaries
        if (not chunks or retrieval_info.low_confidence) and eff_unit_filter and scope_subject_id:
            chunks, retrieval_info = await hybrid_retrieve(
                db,
                vector_store=vector_store,
                secret_store=secret_store,
                query=retrieval_query,
                mode="hybrid",
                top_k=settings.rag_top_k,
                subject_id=scope_subject_id,
                fastembed_cache_dir=cache_dir,
                min_relevance_score=settings.rag_min_relevance_score,
                boost_terms=boost_terms,
                fts_extra_query=fts_extra,
            )

        # Smart scoped selector for real study-intent queries ("Start", "Give most important numerical",
        # "Next", "Formulas", "Revision") so chats grounded in real notes never return 0 excerpts!
        if (
            (not chunks or retrieval_info.low_confidence or study_intent in ("continue_next", "numerical", "formulas"))
            and study_intent is not None
            and (scope_subject_id or scope_unit_id or db.query(DocumentChunk.id).first())
        ):
            after_map = (
                _last_cited_pages_by_doc(db, conv.id)
                if study_intent == "continue_next"
                else None
            )
            scoped_chunks = fetch_scoped_study_chunks(
                db,
                intent=study_intent,
                top_k=settings.rag_top_k,
                subject_id=scope_subject_id,
                unit_id=scope_unit_id,
                topic_id=scope_topic_id,
                topic_title=topic_title,
                after_pages_by_doc=after_map,
            )
            if scoped_chunks and (not chunks or retrieval_info.low_confidence or study_intent == "continue_next" or len(chunks) < 3):
                from app.schemas.rag import RetrievalInfo

                if study_intent in ("continue_next", "start_overview") or not chunks or retrieval_info.low_confidence:
                    chunks = scoped_chunks
                else:
                    seen_ids = {c.chunk_id for c in chunks}
                    chunks = (chunks + [c for c in scoped_chunks if c.chunk_id not in seen_ids])[: settings.rag_top_k]
                retrieval_info = RetrievalInfo(
                    mode_used="hybrid" if retrieval_info.semantic_available else "fts5_only",
                    semantic_available=retrieval_info.semantic_available,
                    semantic_reason=retrieval_info.semantic_reason,
                    total_candidates=max(retrieval_info.total_candidates, len(chunks)),
                    returned_count=len(chunks),
                    best_vector_score=retrieval_info.best_vector_score,
                    low_confidence=False,
                )

    assembled = assemble_context(
        chunks,
        token_budget=settings.rag_context_token_budget,
        low_confidence=retrieval_info.low_confidence,
    )
    retrieval_ms = int((time.monotonic() - t_retrieval_start) * 1000)

    # Syllabus-Gap Ask-First flow: pause BEFORE calling the LLM if the question matches a syllabus
    # topic that has no relevant notes in the uploaded library.
    if (
        not is_regenerate
        and not allow_general_knowledge
        and not saved_attachments
        and assembled.insufficient_context
    ):
        gap = _detect_syllabus_gap(
            db,
            subject_id=conv.subject_id,
            unit_id=conv.unit_id,
            topic_id=conv.topic_id,
            user_text=user_text,
        )
        if gap is not None:
            # Record missing-notes gap distinctly from student-understanding gaps!
            try:
                from app.services.adaptive_service import (
                    record_learning_signal,
                    upsert_knowledge_gap,
                )

                upsert_knowledge_gap(
                    db,
                    concept=str(gap["topic_title"] or user_text[:80]),
                    subject_id=conv.subject_id,
                    unit_id=gap.get("unit_id"),
                    topic_id=gap.get("topic_id"),
                    gap_type="notes_missing",
                    source="syllabus_gap",
                    severity="medium",
                    description="In syllabus, no matching uploaded notes found yet.",
                    commit=False,
                )
                record_learning_signal(
                    db,
                    signal_type="syllabus_gap_hit",
                    subject_id=conv.subject_id,
                    topic_id=gap.get("topic_id"),
                    conversation_id=conv.id,
                    commit=False,
                )
            except Exception as exc:
                logger.debug("Syllabus gap tracking skipped: %s", exc)

            gap_msg = Message(
                conversation_id=conv.id,
                role="assistant",
                content=(
                    f"**{gap['topic_title']}** is in your syllabus, but I didn't find notes for it in your uploaded library. "
                    "Would you like me to teach it using AI knowledge?"
                ),
                retrieval_mode="none",
                retrieval_count=0,
                insufficient_context=True,
                error_message="syllabus_gap_pending",
                duration_ms=int((time.monotonic() - t_turn_start) * 1000),
            )
            db.add(gap_msg)
            conv.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(gap_msg)
            yield _sse_event(
                "meta",
                {
                    "user_message": _serialize_message(user_msg).model_dump(mode="json"),
                    "assistant_message_id": gap_msg.id,
                    "conversation_title": conv.title,
                    "retrieval_info": retrieval_info.model_dump(),
                    "citations": [],
                    "syllabus_gap": {**gap, "original_prompt": user_text},
                },
            )
            yield _sse_event("done", {"assistant_message": _serialize_message(gap_msg).model_dump(mode="json")})
            return

    general = get_general_settings(db)
    assistant_msg = Message(
        conversation_id=conv.id,
        role="assistant",
        content="",
        retrieval_mode="ai_knowledge" if allow_general_knowledge and not assembled.selected_chunks else retrieval_info.mode_used,
        retrieval_count=len(assembled.selected_chunks),
        insufficient_context=assembled.insufficient_context and not saved_attachments and not allow_general_knowledge,
    )
    db.add(assistant_msg)
    db.flush()

    citation_models: list[MessageCitation] = []
    next_idx = 1
    for ch in assembled.selected_chunks:
        cit = MessageCitation(
            message_id=assistant_msg.id,
            citation_index=next_idx,
            document_id=ch.document_id,
            chunk_id=ch.chunk_id,
            filename=ch.filename,
            subject_name=ch.subject_name,
            page_number=ch.page_number,
            section_title=ch.section_title,
            excerpt=ch.excerpt,
            score=ch.score,
            source_type=ch.source_type,
        )
        db.add(cit)
        citation_models.append(cit)
        next_idx += 1
    db.commit()
    db.refresh(assistant_msg)

    image_atts = [a for a in saved_attachments if a.is_image]
    chat_provider = get_active_chat_provider(db)
    fb_chat_provider = get_fallback_provider(db, "chat", exclude_id=chat_provider.id if chat_provider else None)
    image_provider = get_active_image_provider(db) if image_atts else None
    fb_image_provider = (
        get_fallback_provider(db, "image", exclude_id=image_provider.id if image_provider else None)
        if image_atts
        else None
    )

    # When images are attached, FIRST verify whether the candidate model supports image input
    send_images = False
    image_capable: bool | None = None
    image_cap_reason: str | None = None
    skipped_image_notice: str | None = None
    selected_slot = "text"
    gen_provider = chat_provider or fb_chat_provider
    gen_model = gen_provider.chat_model if gen_provider else None

    if image_atts:
        import asyncio

        candidates: list[tuple[AIProviderConfig, str, str]] = []
        seen_pairs: set[tuple[str, str]] = set()
        for p, m, s in (
            (image_provider, image_provider.image_model if image_provider else None, "image"),
            (fb_image_provider, fb_image_provider.image_model if fb_image_provider else None, "image"),
            (chat_provider, chat_provider.chat_model if chat_provider else None, "text"),
            (fb_chat_provider, fb_chat_provider.chat_model if fb_chat_provider else None, "text"),
        ):
            if p is not None and m and (p.base_url, m) not in seen_pairs:
                seen_pairs.add((p.base_url, m))
                candidates.append((p, m, s))

        first_candidate = candidates[0] if candidates else None
        for cand_prov, cand_model, cand_slot in candidates:
            cand_key = secret_store.decrypt(cand_prov.encrypted_api_key)
            cap = await asyncio.to_thread(
                check_model_image_capability,
                base_url=cand_prov.base_url,
                api_key=cand_key,
                model=cand_model,
                provider_type=cand_prov.provider_type,
            )
            image_capable = cap.capable
            image_cap_reason = cap.reason
            if cap.capable is not False:
                gen_provider = cand_prov
                gen_model = cand_model
                selected_slot = cand_slot
                send_images = True
                break

        if not send_images and first_candidate is not None:
            gen_provider = chat_provider or fb_chat_provider or first_candidate[0]
            gen_model = (gen_provider.chat_model if gen_provider else None) or first_candidate[1]
            selected_slot = "text"
            skipped_image_notice = (
                f"Model '{first_candidate[1]}' does not support image input ({image_cap_reason or 'text-only'}). "
                "Assign a vision-capable model in **Settings → AI Providers** to analyze attached images."
            )

    yield _sse_event(
        "meta",
        {
            "user_message": _serialize_message(user_msg).model_dump(mode="json"),
            "assistant_message_id": assistant_msg.id,
            "conversation_title": conv.title,
            "retrieval_info": retrieval_info.model_dump(),
            "citations": [CitationOut.model_validate(c).model_dump(mode="json") for c in citation_models],
            "provider_configured": gen_provider is not None,
            "technical_info": {
                "provider_name": gen_provider.name if gen_provider else "Unconfigured",
                "model": gen_model or "None",
                "slot": selected_slot,
                "scope": topic_title or unit_title or subject_name or "Entire Library",
                "candidates": retrieval_info.total_candidates,
                "selected_chunks": len(assembled.selected_chunks),
                "mode": retrieval_info.mode_used,
                "retrieval_ms": retrieval_ms,
                "reasoning_mode": "reasoning" if reasoning_mode == "reasoning" else "fast",
                **({"image_capable": image_capable, "image_capability_reason": image_cap_reason} if image_atts else {}),
            },
        },
    )

    if gen_provider is None or not gen_model:
        msg = (
            "No AI chat/vision provider is configured yet. Open **Settings → AI Providers** to connect "
            "OpenRouter, NVIDIA NIM, Gemini, OpenAI, Ollama, or any OpenAI-compatible API.\n\n"
        )
        if citation_models:
            msg += (
                f"However, your local knowledge engine retrieved **{len(citation_models)} relevant "
                "source excerpt(s)** shown in the Sources panel."
            )
        assistant_msg.content = msg
        assistant_msg.error_message = "ai_provider_not_configured"
        assistant_msg.duration_ms = int((time.monotonic() - t_turn_start) * 1000)
        db.commit()
        db.refresh(assistant_msg)
        yield _sse_event("delta", {"content": msg})
        yield _sse_event("done", {"assistant_message": _serialize_message(assistant_msg).model_dump(mode="json")})
        return

    assistant_msg.model_used = gen_model
    assistant_msg.provider_name = gen_provider.name
    db.commit()

    # Smart rolling chat memory: compact older turns instead of dropping them after 8 messages
    all_prior = (
        db.query(Message)
        .filter(
            Message.conversation_id == conv.id,
            Message.id.notin_([user_msg.id, assistant_msg.id]),
            Message.role.in_(["user", "assistant"]),
            Message.content != "",
            (Message.error_message.is_(None)) | (Message.error_message != "syllabus_gap_pending"),
        )
        .order_by(Message.created_at)
        .all()
    )
    memory_summary, history = await _maybe_compact_conversation_memory(
        db,
        conv=conv,
        all_prior_messages=all_prior,
        provider=gen_provider,
        model=gen_model,
        secret_store=secret_store,
    )

    profile = get_learner_profile(db)

    from app.services.adaptive_service import (
        build_adaptive_context_block,
        detect_implicit_chat_signals,
        evaluate_adaptation_suggestions,
        record_learning_signal,
        run_background_gap_extraction,
    )
    from app.services.usage_stats_service import estimate_tokens, record_usage_event

    # Continuous zero-cost signal tracking on the student's prompt / regenerate click
    if is_regenerate:
        try:
            record_learning_signal(
                db,
                signal_type="regenerate",
                subject_id=conv.subject_id,
                topic_id=conv.topic_id,
                conversation_id=conv.id,
                message_id=user_msg.id,
                commit=False,
            )
            db.commit()
        except Exception:
            pass
    else:
        for sig in detect_implicit_chat_signals(user_text):
            try:
                record_learning_signal(
                    db,
                    signal_type=sig,
                    subject_id=conv.subject_id,
                    topic_id=conv.topic_id,
                    conversation_id=conv.id,
                    message_id=user_msg.id,
                    concept=topic_title or None,
                    value={"snippet": user_text[:80]},
                    commit=False,
                )
            except Exception:
                pass
        try:
            db.commit()
            evaluate_adaptation_suggestions(db, subject_id=conv.subject_id)
        except Exception:
            pass

    adaptive_block, _adaptive_meta = build_adaptive_context_block(
        db,
        subject_id=conv.subject_id,
        topic_id=conv.topic_id,
        conversation=conv,
    )

    # Pull matching PYQ question embeddings into AI Chat ONLY when pyq_intelligence module is active
    pyq_context_text = ""
    pyq_hits_meta: list[dict[str, Any]] = []
    try:
        from app.services.pyq_service import retrieve_pyq_context_for_chat

        pyq_context_text, pyq_hits_meta = await retrieve_pyq_context_for_chat(
            db,
            vector_store=vector_store,
            secret_store=secret_store,
            query=retrieval_query,
            subject_id=scope_subject_id,
            unit_id=scope_unit_id,
            top_k=3,
            fastembed_cache_dir=cache_dir,
        )
    except Exception as exc:
        logger.debug("PYQ chat context skipped: %s", exc)

    system_prompt = build_system_prompt(
        base_prompt=general.base_system_prompt,
        profile=profile,
        adaptive_block=adaptive_block,
        subject_name=subject_name,
        unit_title=unit_title,
        topic_title=topic_title,
        has_context=bool(assembled.selected_chunks),
        insufficient_context=(assembled.insufficient_context and not saved_attachments and not pyq_context_text),
        allow_general_knowledge=allow_general_knowledge,
        conversation_summary=memory_summary,
        mentioned_labels=mentioned_labels or None,
        used_supporting_materials=used_supporting_materials,
        has_pyq_context=bool(pyq_context_text),
    )

    llm_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    total_hist_chars = sum(len(h.content or "") for h in history)
    per_msg_cap = (
        max(500, _MAX_VERBATIM_HISTORY_CHARS // max(1, len(history)))
        if total_hist_chars > _MAX_VERBATIM_HISTORY_CHARS
        else 100_000
    )
    for h in history:
        llm_messages.append({"role": h.role, "content": _trim_history_message(h.role, h.content, per_msg_cap)})

    # Compose current user prompt with delimited untrusted retrieved context & attachments
    user_parts_text: list[str] = []
    if assembled.formatted_context:
        user_parts_text.append(
            f"<retrieved_context>\n{assembled.formatted_context}\n</retrieved_context>\n"
        )
    if pyq_context_text:
        user_parts_text.append(
            f"<retrieved_pyqs>\n{pyq_context_text}\n</retrieved_pyqs>\n"
        )
    for att in saved_attachments:
        if att.extracted_text:
            user_parts_text.append(
                f"<attached_file name=\"{att.filename}\">\n{att.extracted_text}\n</attached_file>\n"
            )
    user_parts_text.append(f"Student question:\n{user_text}")
    combined_prompt = "\n".join(user_parts_text)

    if image_atts and not send_images and skipped_image_notice:
        has_user_text = bool((user_text or "").strip()) and user_text.strip() != "(See attached material)"
        has_other_att_text = any(a.extracted_text for a in saved_attachments if not a.is_image)
        if not has_user_text and not has_other_att_text:
            assistant_msg.content = skipped_image_notice
            assistant_msg.duration_ms = int((time.monotonic() - t_turn_start) * 1000)
            conv.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(assistant_msg)
            yield _sse_event("delta", {"content": skipped_image_notice})
            yield _sse_event("done", {"assistant_message": _serialize_message(assistant_msg).model_dump(mode="json")})
            return

    if image_atts and send_images:
        content_blocks: list[dict[str, Any]] = [{"type": "text", "text": combined_prompt}]
        for img_att in image_atts:
            img_path = settings.data_dir / img_att.stored_path
            if img_path.exists():
                b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                content_blocks.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{img_att.mime_type};base64,{b64}"},
                    }
                )
        llm_messages.append({"role": "user", "content": content_blocks})
    else:
        llm_messages.append({"role": "user", "content": combined_prompt})

    # Build ordered failover list: Primary → User-configured fallback
    stream_attempts: list[tuple[AIProviderConfig, str]] = [(gen_provider, gen_model)]
    fb_role = "image" if (selected_slot == "image" and send_images) else "chat"
    fb_stream_p = get_fallback_provider(db, fb_role, exclude_id=gen_provider.id)
    if fb_stream_p is not None:
        fb_m = fb_stream_p.image_model if fb_role == "image" else fb_stream_p.chat_model
        if fb_m and (fb_stream_p.id, fb_m) != (gen_provider.id, gen_model):
            stream_attempts.append((fb_stream_p, fb_m))

    accumulated: list[str] = []
    safe_reasoning_effort = "none" if reasoning_mode != "reasoning" else None
    if skipped_image_notice:
        prefix = f"_{skipped_image_notice}_\n\n"
        accumulated.append(prefix)
        yield _sse_event("delta", {"content": prefix})

    last_error: str | None = None
    succeeded = False
    stream_usage: dict[str, Any] = {}
    used_prov: AIProviderConfig = gen_provider
    used_model: str = gen_model
    for attempt_idx, (cur_prov, cur_model) in enumerate(stream_attempts):
        cur_key = secret_store.decrypt(cur_prov.encrypted_api_key)
        emitted_this_attempt = False
        stream_usage.clear()
        try:
            async for delta in stream_chat_completion(
                base_url=cur_prov.base_url,
                api_key=cur_key,
                provider_type=cur_prov.provider_type,
                model=cur_model,
                messages=llm_messages,
                temperature=cur_prov.temperature,
                max_tokens=cur_prov.max_tokens if cur_prov.max_tokens and cur_prov.max_tokens > 0 else None,
                timeout_seconds=max(cur_prov.timeout_seconds, 180),
                reasoning_effort=safe_reasoning_effort,
                usage_out=stream_usage,
            ):
                if not emitted_this_attempt and attempt_idx > 0:
                    assistant_msg.model_used = cur_model
                    assistant_msg.provider_name = cur_prov.name
                    db.commit()
                emitted_this_attempt = True
                accumulated.append(delta)
                yield _sse_event("delta", {"content": delta})
            succeeded = True
            used_prov = cur_prov
            used_model = cur_model
            assistant_msg.model_used = cur_model
            assistant_msg.provider_name = cur_prov.name
            break
        except AIProviderError as exc:
            last_error = str(exc)
            if not emitted_this_attempt and attempt_idx + 1 < len(stream_attempts):
                logger.warning(
                    "Primary provider %s (%s) failed before streaming (%s); retrying with fallback %s.",
                    cur_prov.name,
                    cur_model,
                    last_error,
                    stream_attempts[attempt_idx + 1][0].name,
                )
                continue
            break
        except Exception as exc:
            last_error = f"Unexpected streaming error: {exc}"
            logger.exception("Chat streaming error: %s", exc)
            if not emitted_this_attempt and attempt_idx + 1 < len(stream_attempts):
                continue
            break

    if not succeeded and last_error:
        assistant_msg.content = "".join(accumulated)
        assistant_msg.error_message = last_error
        assistant_msg.duration_ms = int((time.monotonic() - t_turn_start) * 1000)
        db.commit()
        db.refresh(assistant_msg)
        yield _sse_event("error", {"message": last_error})
        yield _sse_event("done", {"assistant_message": _serialize_message(assistant_msg).model_dump(mode="json")})
        return

    final_content = "".join(accumulated).strip()
    total_dur_ms = int((time.monotonic() - t_turn_start) * 1000)
    assistant_msg.content = final_content
    assistant_msg.duration_ms = total_dur_ms
    conv.updated_at = datetime.now(timezone.utc)

    # Record honest token telemetry (exact when returned by provider, clearly flagged if estimated)
    try:
        est_inp_text = system_prompt + "\n" + "\n".join(str(m.get("content", "")) for m in history) + "\n" + combined_prompt
        has_exact = bool(stream_usage.get("prompt_tokens") or stream_usage.get("completion_tokens"))
        inp_tok = int(stream_usage.get("prompt_tokens") or estimate_tokens(est_inp_text))
        out_tok = int(stream_usage.get("completion_tokens") or estimate_tokens(final_content))
        tot_tok = int(stream_usage.get("total_tokens") or (inp_tok + out_tok))
        record_usage_event(
            db,
            purpose="chat",
            provider_name=used_prov.name,
            model=used_model,
            is_local=bool(used_prov.is_local),
            subject_id=conv.subject_id,
            conversation_id=conv.id,
            input_tokens=inp_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            tokens_estimated=not has_exact,
            duration_ms=total_dur_ms,
            commit=False,
        )
    except Exception as exc:
        logger.debug("Chat usage recording skipped: %s", exc)

    db.commit()
    db.refresh(assistant_msg)
    yield _sse_event("done", {"assistant_message": _serialize_message(assistant_msg).model_dump(mode="json")})

    # Optional zero-latency background LLM gap extraction (only when toggled ON in Settings)
    if getattr(profile, "llm_gap_extractor_enabled", False) and not is_regenerate:
        import asyncio

        asyncio.create_task(
            run_background_gap_extraction(
                user_text=user_text,
                assistant_text=final_content,
                subject_id=conv.subject_id,
                topic_id=conv.topic_id,
                conversation_id=conv.id,
                provider_id=used_prov.id,
                model=used_model,
                secret_store=secret_store,
            )
        )
