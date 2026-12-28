from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

import threading

from app.api.deps import AppContext, get_ctx
from app.core.exceptions import NotFoundError, ScoreOSError
from app.database.session import get_db, get_session_factory
from app.document_processing.validators import resolve_safe_child, safe_media_type

_FASTEMBED_INSTALL_LOCK = threading.Lock()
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
    SetFallbackRequest,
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


@router.post("/providers/fallback", response_model=ProviderRoutingSummaryOut)
def set_provider_fallback(
    payload: SetFallbackRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderRoutingSummaryOut:
    return chat_service.set_provider_fallback(db, payload.role, payload.provider_id, ctx.settings)


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: str, db: Session = Depends(get_db)) -> None:
    chat_service.delete_provider(db, provider_id)


@router.post("/providers/{provider_id}/test", response_model=ProviderTestResult)
async def test_provider(
    provider_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderTestResult:
    return await chat_service.test_provider(db, provider_id, ctx.secret_store, settings=ctx.settings)


@router.post("/providers/fetch-models", response_model=ProviderModelsResult)
async def fetch_models_preview(
    payload: FetchModelsPreviewRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProviderModelsResult:
    return await chat_service.fetch_provider_models_preview(db, payload, ctx.secret_store)


def _install_fastembed_package(log_cb=None) -> tuple[bool, str]:
    """Installs fastembed>=0.6.0 into the CURRENT running Python environment (sys.executable)."""
    import importlib
    import shutil
    import subprocess
    import sys

    uv_bin = shutil.which("uv")
    if uv_bin:
        cmd = [uv_bin, "pip", "install", "--python", sys.executable, "fastembed>=0.6.0"]
    else:
        # Ensure pip exists inside venvs created without pip
        probe = subprocess.run(
            [sys.executable, "-m", "pip", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode != 0:
            subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], check=False)
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-input",
            "--prefer-binary",
            "fastembed>=0.6.0",
        ]

    if log_cb:
        log_cb(f"Running: {' '.join(cmd)}")
    tail: list[str] = []
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            tail.append(line)
            if len(tail) > 12:
                tail.pop(0)
            if log_cb:
                log_cb(line)
        code = proc.wait(timeout=600)
    except Exception as exc:
        return False, f"Failed to run installer: {exc}"

    importlib.invalidate_caches()
    if code != 0:
        detail = "\n".join(tail[-5:]) or f"exit code {code}"
        return False, f"Installing fastembed failed: {detail}"
    return True, "fastembed installed successfully."


@router.post("/providers/local-embeddings/install-and-download")
async def install_and_download_local_embeddings(
    ctx: AppContext = Depends(get_ctx),
) -> StreamingResponse:
    """SSE stream: auto-installs fastembed if missing, downloads E5-small (~118 MB), and activates it."""
    import asyncio
    import json
    import threading
    from app.rag.embeddings.local_embedder import (
        DEFAULT_LOCAL_EMBEDDING_MODEL,
        MULTILINGUAL_E5_SMALL_EST_MB,
        dir_has_complete_model,
        embed_texts_local,
        get_fastembed_import_error,
        is_fastembed_available,
        model_cache_size_bytes,
        remove_incomplete_model_cache,
    )

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, dict[str, object]] | None] = asyncio.Queue()

    def emit(event_name: str, payload: dict[str, object]) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, (event_name, payload))

    def worker() -> None:
        cache_dir = ctx.settings.indexes_dir / "models" / "fastembed"
        installed_pkg = False
        try:
            emit(
                "progress",
                {
                    "stage": "checking",
                    "percent": 5,
                    "downloaded_mb": 0.0,
                    "total_mb": MULTILINGUAL_E5_SMALL_EST_MB,
                    "message": "Checking Python environment for fastembed…",
                },
            )
            import_err = get_fastembed_import_error()
            if import_err is not None:
                if not _FASTEMBED_INSTALL_LOCK.acquire(blocking=False):
                    emit("error", {"message": "Another fastembed installation is already running. Please wait for it to finish."})
                    return
                try:
                    emit("log", {"line": f"fastembed not ready ({import_err}). Installing automatically…"})
                    emit(
                        "progress",
                        {
                            "stage": "installing_pkg",
                            "percent": 12,
                            "downloaded_mb": 0.0,
                            "total_mb": MULTILINGUAL_E5_SMALL_EST_MB,
                            "message": "Installing optional fastembed package…",
                        },
                    )
                    ok, msg = _install_fastembed_package(log_cb=lambda line: emit("log", {"line": line}))
                finally:
                    _FASTEMBED_INSTALL_LOCK.release()
                if not ok:
                    emit("error", {"message": msg})
                    return
                installed_pkg = True
                post_err = get_fastembed_import_error()
                if post_err is not None:
                    emit(
                        "error",
                        {
                            "message": (
                                f"fastembed was installed, but Python still cannot import it ({post_err}). "
                                "If on Windows, install Microsoft Visual C++ Redistributable (x64) and restart ScoreOS."
                            )
                        },
                    )
                    return
                emit("log", {"line": "fastembed package ready!"})
            else:
                emit("log", {"line": "fastembed is already installed."})

            cache_dir.mkdir(parents=True, exist_ok=True)
            if not dir_has_complete_model(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL):
                remove_incomplete_model_cache(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL)

            stop_monitor = threading.Event()

            def monitor_bytes() -> None:
                while not stop_monitor.is_set():
                    mb = round(model_cache_size_bytes(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL) / (1024 * 1024), 1)
                    frac = min(1.0, mb / MULTILINGUAL_E5_SMALL_EST_MB)
                    pct = int(28 + frac * 60)
                    emit(
                        "progress",
                        {
                            "stage": "downloading_model",
                            "percent": pct,
                            "downloaded_mb": mb,
                            "total_mb": MULTILINGUAL_E5_SMALL_EST_MB,
                            "message": (
                                f"Downloading {DEFAULT_LOCAL_EMBEDDING_MODEL} ({mb:.1f} / ~{MULTILINGUAL_E5_SMALL_EST_MB:.0f} MB)…"
                            ),
                        },
                    )
                    stop_monitor.wait(0.45)

            emit(
                "progress",
                {
                    "stage": "downloading_model",
                    "percent": 28,
                    "downloaded_mb": round(
                        model_cache_size_bytes(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL) / (1024 * 1024), 1
                    ),
                    "total_mb": MULTILINGUAL_E5_SMALL_EST_MB,
                    "message": f"Downloading {DEFAULT_LOCAL_EMBEDDING_MODEL} (~{MULTILINGUAL_E5_SMALL_EST_MB:.0f} MB)…",
                },
            )
            emit("log", {"line": f"Cache directory: {cache_dir}"})
            mon_thread = threading.Thread(target=monitor_bytes, daemon=True)
            mon_thread.start()
            try:
                res = embed_texts_local(
                    ["warmup"],
                    model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                    cache_dir=cache_dir,
                    input_type="query",
                )
            finally:
                stop_monitor.set()
                mon_thread.join(timeout=1.5)

            emit(
                "progress",
                {
                    "stage": "activating",
                    "percent": 94,
                    "downloaded_mb": round(
                        model_cache_size_bytes(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL) / (1024 * 1024), 1
                    ),
                    "total_mb": MULTILINGUAL_E5_SMALL_EST_MB,
                    "message": "Verifying ONNX model & activating local provider…",
                },
            )
            if not is_fastembed_available() or not dir_has_complete_model(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL):
                emit("error", {"message": "Model download finished without a valid ONNX file. Please retry."})
                return

            factory = get_session_factory()
            with factory() as db:
                provider = chat_service.ensure_local_embedding_provider(db)
                is_default = bool(provider.is_default_embedding) if provider else False
                provider_id = provider.id if provider else None

            emit(
                "done",
                {
                    "ok": True,
                    "model": res.model,
                    "dimension": res.dimension,
                    "provider_id": provider_id,
                    "is_default": is_default,
                    "installed_package": installed_pkg,
                    "cache_dir": str(cache_dir),
                    "downloaded_mb": round(
                        model_cache_size_bytes(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL) / (1024 * 1024), 1
                    ),
                },
            )
        except Exception as exc:
            emit("error", {"message": str(exc)})
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=worker, name="scoreos-fastembed-install", daemon=True).start()

    async def event_stream():
        while True:
            item = await queue.get()
            if item is None:
                break
            evt, payload = item
            yield f"event: {evt}\ndata: {json.dumps(payload)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/providers/local-embeddings/download")
async def download_local_embeddings(
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, object]:
    """One-click install (if needed), download, and activation of Multilingual E5 Small (~118 MB)."""
    import asyncio
    from app.core.exceptions import ScoreOSError
    from app.rag.embeddings.local_embedder import (
        DEFAULT_LOCAL_EMBEDDING_MODEL,
        embed_texts_local,
        get_fastembed_import_error,
        remove_incomplete_model_cache,
    )

    if get_fastembed_import_error() is not None:
        if not _FASTEMBED_INSTALL_LOCK.acquire(blocking=False):
            raise ScoreOSError(
                "Another fastembed installation is already running. Please wait.",
                code="fastembed_install_busy",
                status_code=409,
            )
        try:
            ok, msg = await asyncio.to_thread(_install_fastembed_package)
        finally:
            _FASTEMBED_INSTALL_LOCK.release()
        if not ok:
            raise ScoreOSError(msg, code="fastembed_install_failed", status_code=500)
        post_err = get_fastembed_import_error()
        if post_err is not None:
            raise ScoreOSError(
                f"fastembed installed but cannot be imported: {post_err}",
                code="fastembed_import_failed",
                status_code=500,
            )

    cache_dir = ctx.settings.indexes_dir / "models" / "fastembed"
    cache_dir.mkdir(parents=True, exist_ok=True)
    remove_incomplete_model_cache(cache_dir, DEFAULT_LOCAL_EMBEDDING_MODEL)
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
        "is_default": bool(provider.is_default_embedding) if provider else False,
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


def _parse_id_list(raw: str) -> list[str]:
    import json

    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


@router.post("/chat/conversations/{conversation_id}/messages/stream")
async def stream_message(
    conversation_id: str,
    content: str = Form(""),
    reasoning_mode: str = Form("fast"),
    allow_general_knowledge: bool = Form(False),
    mention_document_ids: str = Form("[]"),
    mention_subject_ids: str = Form("[]"),
    mention_unit_ids: str = Form("[]"),
    mention_topic_ids: str = Form("[]"),
    uploaded_document_ids: str = Form("[]"),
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
    doc_ids = _parse_id_list(mention_document_ids)
    uploaded_doc_ids = _parse_id_list(uploaded_document_ids)
    subj_ids = _parse_id_list(mention_subject_ids)
    unit_ids = _parse_id_list(mention_unit_ids)
    topic_ids = _parse_id_list(mention_topic_ids)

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
                mention_document_ids=doc_ids or None,
                uploaded_document_ids=uploaded_doc_ids or None,
                mention_subject_ids=subj_ids or None,
                mention_unit_ids=unit_ids or None,
                mention_topic_ids=topic_ids or None,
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
    return FileResponse(target, media_type=safe_media_type(target))
