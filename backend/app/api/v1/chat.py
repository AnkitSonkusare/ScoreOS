from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import AppContext, get_ctx
from app.core.exceptions import NotFoundError
from app.database.session import get_db, get_session_factory
from app.document_processing.validators import resolve_safe_child
from app.models.chat import MessageAttachment
from app.schemas.chat import (
    ConversationCreate,
    ConversationDetailOut,
    ConversationOut,
    ConversationUpdate,
    FetchModelsPreviewRequest,
    ProviderCreate,
    ProviderModelsResult,
    ProviderOut,
    ProviderRoutingSummaryOut,
    ProviderTestResult,
    ProviderUpdate,
    SetDefaultProviderRequest,
)
from app.services import chat_service

router = APIRouter(tags=["ai_chat"])


# --- AI Providers ---

@router.get("/providers/routing", response_model=ProviderRoutingSummaryOut)
def get_provider_routing(
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderRoutingSummaryOut:
    return chat_service.get_active_routing(db, ctx.settings)


@router.get("/providers", response_model=list[ProviderOut])
def list_providers(db: Session = Depends(get_db)) -> list[ProviderOut]:
    return chat_service.list_providers(db)


@router.post("/providers", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
def create_provider(
    payload: ProviderCreate,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderOut:
    return chat_service.create_provider(db, payload, ctx.secret_store)


@router.patch("/providers/{provider_id}", response_model=ProviderOut)
def update_provider(
    provider_id: str,
    payload: ProviderUpdate,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderOut:
    return chat_service.update_provider(db, provider_id, payload, ctx.secret_store)


@router.post("/providers/{provider_id}/set-default", response_model=ProviderOut)
def set_default_provider(
    provider_id: str,
    payload: SetDefaultProviderRequest,
    db: Session = Depends(get_db),
) -> ProviderOut:
    return chat_service.set_default_provider(db, provider_id, payload.role)


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: str, db: Session = Depends(get_db)) -> None:
    chat_service.delete_provider(db, provider_id)


@router.post("/providers/{provider_id}/test", response_model=ProviderTestResult)
async def test_provider(
    provider_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderTestResult:
    return await chat_service.test_provider(db, provider_id, ctx.secret_store)


@router.post("/providers/fetch-models", response_model=ProviderModelsResult)
async def fetch_models_preview(
    payload: FetchModelsPreviewRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderModelsResult:
    return await chat_service.fetch_provider_models_preview(db, payload, ctx.secret_store)


@router.post("/providers/local-embeddings/download")
async def download_local_embeddings(
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, object]:
    """One-click download & activation of the ~118 MB offline Multilingual E5 Small ONNX model."""
    import asyncio
    from app.rag.embeddings.local_embedder import (
        DEFAULT_LOCAL_EMBEDDING_MODEL,
        embed_texts_local,
        is_fastembed_available,
    )

    if not is_fastembed_available():
        from app.core.exceptions import ScoreOSError

        raise ScoreOSError(
            "fastembed is not installed in this Python environment. Install it from backend/requirements-optional.txt.",
            code="fastembed_missing",
            status_code=400,
        )
    cache_dir = ctx.settings.indexes_dir / "models" / "fastembed"
    res = await asyncio.to_thread(
        embed_texts_local,
        ["warmup"],
        model=DEFAULT_LOCAL_EMBEDDING_MODEL,
        cache_dir=cache_dir,
        input_type="query",
    )
    provider = chat_service.ensure_local_embedding_provider(db)
    return {
        "ok": True,
        "model": res.model,
        "dimension": res.dimension,
        "provider_id": provider.id if provider else None,
        "cache_dir": str(cache_dir),
    }


@router.post("/providers/{provider_id}/models", response_model=ProviderModelsResult)
async def list_provider_models(
    provider_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderModelsResult:
    return await chat_service.fetch_provider_models(db, provider_id, ctx.secret_store)


# --- Conversations & Grounded Streaming Chat ---

@router.get("/chat/conversations", response_model=list[ConversationOut])
def list_conversations(
    subject_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    return chat_service.list_conversations(db, subject_id=subject_id)


@router.post("/chat/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate, db: Session = Depends(get_db)
) -> ConversationOut:
    return chat_service.create_conversation(db, payload)


@router.get("/chat/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: str, db: Session = Depends(get_db)
) -> ConversationDetailOut:
    return chat_service.get_conversation_detail(db, conversation_id)


@router.patch("/chat/conversations/{conversation_id}", response_model=ConversationOut)
def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    db: Session = Depends(get_db),
) -> ConversationOut:
    return chat_service.update_conversation(db, conversation_id, payload)


@router.delete("/chat/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)) -> None:
    chat_service.delete_conversation(db, conversation_id)


@router.post("/chat/conversations/{conversation_id}/messages/stream")
async def stream_message(
    conversation_id: str,
    content: str = Form(""),
    reasoning_mode: str = Form("fast"),
    allow_general_knowledge: bool = Form(False),
    use_web_search: bool = Form(False),
    files: list[UploadFile] | None = File(None),
    ctx: AppContext = Depends(get_ctx),
) -> StreamingResponse:
    # Pre-read uploaded files before returning StreamingResponse so Starlette won't close temp streams early
    buffered_files: list[tuple[str, str | None, bytes]] = []
    if files:
        for upload in files:
            data = await upload.read()
            if data:
                buffered_files.append((upload.filename or "attachment", upload.content_type, data))

    factory = get_session_factory()
    safe_mode = "reasoning" if reasoning_mode == "reasoning" else "fast"

    async def event_generator():
        with factory() as db:
            async for chunk in chat_service.stream_conversation_turn(
                db,
                conversation_id=conversation_id,
                user_text=content,
                attachments=buffered_files or None,
                settings=ctx.settings,
                vector_store=ctx.vector_store,
                secret_store=ctx.secret_store,
                is_regenerate=False,
                reasoning_mode=safe_mode,
                allow_general_knowledge=allow_general_knowledge,
                use_web_search=use_web_search,
            ):
                yield chunk

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/conversations/{conversation_id}/regenerate")
async def regenerate_message(
    conversation_id: str,
    reasoning_mode: str = Form("fast"),
    ctx: AppContext = Depends(get_ctx),
) -> StreamingResponse:
    factory = get_session_factory()
    safe_mode = "reasoning" if reasoning_mode == "reasoning" else "fast"

    async def event_generator():
        with factory() as db:
            async for chunk in chat_service.stream_conversation_turn(
                db,
                conversation_id=conversation_id,
                user_text="",
                attachments=None,
                settings=ctx.settings,
                vector_store=ctx.vector_store,
                secret_store=ctx.secret_store,
                is_regenerate=True,
                reasoning_mode=safe_mode,
            ):
                yield chunk

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/chat/attachments/{attachment_id}/file")
def get_attachment_file(
    attachment_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> FileResponse:
    att = db.query(MessageAttachment).filter(MessageAttachment.id == attachment_id).first()
    if not att:
        raise NotFoundError("Attachment", attachment_id)
    target = resolve_safe_child(ctx.settings.data_dir, att.stored_path)
    if not target.is_file():
        raise NotFoundError("Attachment file")
    return FileResponse(target, media_type=att.mime_type)
