from __future__ import annotations

import asyncio
import json
import logging
import shutil
import threading
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.events import event_hub
from app.core.secrets import SecretStore
from app.database.session import get_session_factory
from app.document_processing.chunking.semantic_chunker import chunk_pages
from app.document_processing.indexing.indexer import (
    embed_document_chunks,
    replace_extracted_content,
    replace_extracted_pages_only,
)
from app.document_processing.ocr.provider import UnavailableOCRProvider, get_ocr_provider
from app.document_processing.ocr.vision_ocr import transcribe_page_with_vision
from app.document_processing.parsers.factory import parse_document
from app.document_processing.validators import resolve_safe_child
from app.models.chat import AIProviderConfig
from app.models.document import Document, ProcessingJob
from app.models.system import ActivityLog
from app.rag.vector_store import QdrantLocalAdapter

logger = logging.getLogger(__name__)


class ProcessingWorker:
    """Asynchronous local document-processing queue backed by SQLite ``processing_jobs``.

    Safely resumes queued/interrupted jobs across backend restarts.
    """

    def __init__(
        self,
        settings: Settings,
        vector_store: QdrantLocalAdapter,
        secret_store: SecretStore,
    ) -> None:
        self._settings = settings
        self._vector_store = vector_store
        self._secret_store = secret_store
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._active_lock = threading.Lock()
        self._active_cancel_events: set[threading.Event] = set()
        self._cancelled_job_ids: set[str] = set()

    async def start(self) -> None:
        self._stopping = False
        self._recover_pending_jobs()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop(), name="scoreos-doc-worker")
            logger.info("Document processing worker started.")

    async def stop(self) -> None:
        self._stopping = True
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    def _recover_pending_jobs(self) -> None:
        """Re-queues jobs interrupted by an unclean shutdown."""
        factory = get_session_factory()
        with factory() as db:
            in_flight = (
                db.query(ProcessingJob)
                .filter(
                    ProcessingJob.status.in_(
                        ["queued", "processing", "extracting", "chunking", "indexing"]
                    )
                )
                .order_by(ProcessingJob.created_at)
                .all()
            )
            for job in in_flight:
                job.status = "queued"
                job.stage_message = "Resumed after restart"
                doc = db.query(Document).filter(Document.id == job.document_id).first()
                if doc and doc.status != "completed":
                    doc.status = "queued"
                self._queue.put_nowait(job.id)
            if in_flight:
                db.commit()
                logger.info("Recovered %d pending processing job(s) after startup.", len(in_flight))

    async def enqueue(self, job_id: str) -> None:
        with self._active_lock:
            self._cancelled_job_ids.discard(job_id)
        await self._queue.put(job_id)

    async def cancel_all_jobs(self) -> dict[str, object]:
        """Stops all running and queued document-processing jobs immediately.

        Signals active worker threads via per-job ``threading.Event`` flags so in-flight
        Vision HTTP streams and page loops abort cleanly without corrupting saved pages.
        """
        drained = 0
        drained_ids: list[str] = []
        while True:
            try:
                jid = self._queue.get_nowait()
                drained_ids.append(jid)
                self._queue.task_done()
                drained += 1
            except asyncio.QueueEmpty:
                break

        with self._active_lock:
            active_events = list(self._active_cancel_events)
            for ev in active_events:
                ev.set()
            self._cancelled_job_ids.update(drained_ids)

        factory = get_session_factory()
        cancelled_rows: list[dict[str, object]] = []
        now = datetime.now(timezone.utc)
        with factory() as db:
            in_flight = (
                db.query(ProcessingJob)
                .filter(
                    ProcessingJob.status.in_(
                        ["queued", "processing", "extracting", "chunking", "indexing"]
                    )
                )
                .all()
            )
            doc_ids: set[str] = set()
            for job in in_flight:
                with self._active_lock:
                    self._cancelled_job_ids.add(job.id)
                job.status = "failed"
                job.progress = 0
                job.stage_message = "Stopped by user"
                job.error_message = "Stopped by user"
                job.completed_at = now
                doc_ids.add(job.document_id)
                cancelled_rows.append(
                    {
                        "job_id": job.id,
                        "document_id": job.document_id,
                    }
                )

            docs_by_id: dict[str, Document] = {}
            if doc_ids:
                for doc in db.query(Document).filter(Document.id.in_(doc_ids)).all():
                    docs_by_id[doc.id] = doc
                    if doc.status in ("queued", "processing", "extracting", "chunking", "indexing"):
                        if doc.page_count > 0 and doc.word_count > 0:
                            # Preserve previously completed extraction instead of showing the doc as broken
                            doc.status = "completed"
                            doc.progress = 100
                        else:
                            doc.status = "failed"
                            doc.progress = 0
                        doc.error_message = "Stopped by user"
            db.commit()

            for item in cancelled_rows:
                doc = docs_by_id.get(str(item["document_id"]))
                await event_hub.broadcast(
                    "job.updated",
                    {
                        "job_id": item["job_id"],
                        "document_id": item["document_id"],
                        "document_name": doc.original_filename if doc else "Document",
                        "status": "failed",
                        "progress": 0,
                        "stage_message": "Stopped by user",
                        "error_message": "Stopped by user",
                        "embedding_status": doc.embedding_status if doc else "none",
                    },
                )

        logger.info(
            "Stopped all background processes: cancelled_jobs=%d, drained_queue=%d, signaled_active=%d",
            len(cancelled_rows),
            drained,
            len(active_events),
        )
        return {
            "ok": True,
            "cancelled_jobs": len(cancelled_rows),
            "drained_queue": drained,
            "stopped_active": len(active_events),
        }

    async def _run_loop(self) -> None:
        while not self._stopping:
            try:
                job_id = await self._queue.get()
                try:
                    await self.process_job(job_id)
                finally:
                    self._queue.task_done()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Unhandled error in document worker loop: %s", exc)

    async def _update_state(
        self,
        db: Session,
        job: ProcessingJob,
        doc: Document,
        *,
        status: str,
        progress: int,
        message: str,
        error: str | None = None,
        engine_label: str | None = None,
    ) -> None:
        job.status = status
        job.progress = progress
        job.stage_message = message
        job.error_message = error
        if status == "processing" and job.started_at is None:
            job.started_at = datetime.now(timezone.utc)
        if status in ("completed", "failed"):
            job.completed_at = datetime.now(timezone.utc)
            if job.started_at:
                try:
                    delta = (job.completed_at - job.started_at).total_seconds()
                    if delta >= 0:
                        job.duration_ms = int(delta * 1000)
                except Exception:
                    pass

        if job.job_type != "embed_only":
            doc.status = status
            doc.progress = progress
            doc.error_message = error
            if status in ("completed", "failed") and job.duration_ms is not None:
                doc.processing_ms = job.duration_ms
        db.commit()

        await event_hub.broadcast(
            "job.updated",
            {
                "job_id": job.id,
                "document_id": doc.id,
                "document_name": doc.original_filename,
                "status": status,
                "progress": progress,
                "stage_message": message,
                "error_message": error,
                "embedding_status": doc.embedding_status,
                **({"duration_ms": job.duration_ms} if job.duration_ms is not None else {}),
                **({"engine_label": engine_label} if engine_label else {}),
            },
        )

    async def process_job(self, job_id: str) -> None:
        with self._active_lock:
            if job_id in self._cancelled_job_ids:
                self._cancelled_job_ids.discard(job_id)
                return
            cancel_event = threading.Event()
            self._active_cancel_events.add(cancel_event)

        try:
            await self._process_job_inner(job_id, cancel_event)
        finally:
            with self._active_lock:
                self._active_cancel_events.discard(cancel_event)
                self._cancelled_job_ids.discard(job_id)

    async def _process_job_inner(self, job_id: str, cancel_event: threading.Event) -> None:
        factory = get_session_factory()
        with factory() as db:
            job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
            if job is None:
                return
            if job.status in ("failed", "completed") and job.error_message == "Stopped by user":
                return
            doc = db.query(Document).filter(Document.id == job.document_id).first()
            if doc is None:
                job.status = "failed"
                job.error_message = "Document record no longer exists."
                db.commit()
                return

            job.attempts += 1
            t_job_start = time.monotonic()
            if job.started_at is None:
                job.started_at = datetime.now(timezone.utc)
            try:
                if cancel_event.is_set():
                    raise InterruptedError("Stopped by user")
                if job.job_type == "embed_only":
                    await self._update_state(
                        db, job, doc, status="indexing", progress=50, message="Generating vector embeddings…"
                    )
                    emb_status, emb_warn = await embed_document_chunks(
                        db,
                        doc,
                        vector_store=self._vector_store,
                        secret_store=self._secret_store,
                        fastembed_cache_dir=self._settings.indexes_dir / "models" / "fastembed",
                        allow_local_fallback=self._settings.allow_local_embedding_fallback,
                    )
                    if emb_warn:
                        warnings = json.loads(doc.warnings_json or "[]")
                        if emb_warn not in warnings:
                            warnings.append(emb_warn)
                        doc.warnings_json = json.dumps(warnings)
                        db.commit()
                    elapsed_ms = int((time.monotonic() - t_job_start) * 1000)
                    job.duration_ms = elapsed_ms
                    final_msg = (
                        f"Semantic embeddings indexed in Qdrant ({elapsed_ms / 1000:.1f}s)"
                        if emb_status == "completed"
                        else (emb_warn or f"Embedding status: {emb_status}")
                    )
                    await self._update_state(
                        db, job, doc, status="completed", progress=100, message=final_msg
                    )
                    return

                # Standard full ingest / reprocess pipeline
                await self._update_state(
                    db, job, doc, status="processing", progress=10, message="Validating stored file…"
                )
                file_path = resolve_safe_child(self._settings.data_dir, doc.stored_path)
                if not file_path.exists():
                    raise FileNotFoundError(f"Stored document missing at {doc.stored_path}")

                # Clear old extracted assets cleanly before reprocessing
                doc_assets_dir = self._settings.extracted_assets_dir / doc.id
                if doc_assets_dir.exists():
                    shutil.rmtree(doc_assets_dir, ignore_errors=True)

                await self._update_state(
                    db, job, doc, status="extracting", progress=20, message="Opening document and reading pages…"
                )
                ocr_provider = (
                    get_ocr_provider(self._settings.ocr_engine)
                    if self._settings.ocr_allow_local_fallback
                    else UnavailableOCRProvider()
                )
                vision_ocr_fn = None
                vision_state: dict[str, object] = {"failures": 0, "disabled": False, "last_error": None}
                vision_state_lock = threading.Lock()
                vision_max_workers = 1
                engine_label = (
                    f"Vision + {ocr_provider.name} (local)"
                    if ocr_provider.is_available
                    else "Vision AI (not configured)"
                )

                # Vision-only page-by-page pipeline: route uploaded resources directly to the Vision (Image) slot.
                # OCR slot & local OCR are disabled unless ocr_allow_local_fallback is explicitly turned on.
                img_prov = (
                    db.query(AIProviderConfig)
                    .filter(
                        AIProviderConfig.is_default_image.is_(True),
                        AIProviderConfig.is_enabled.is_(True),
                        AIProviderConfig.image_model.isnot(None),
                    )
                    .first()
                )
                chat_prov = (
                    db.query(AIProviderConfig)
                    .filter(
                        AIProviderConfig.is_default_chat.is_(True),
                        AIProviderConfig.is_enabled.is_(True),
                        AIProviderConfig.chat_model.isnot(None),
                    )
                    .first()
                    if job.job_type in ("vision_ocr", "ocr_only")
                    else None
                )
                chosen_prov = img_prov or chat_prov
                chosen_model = (
                    img_prov.image_model
                    if img_prov
                    else (chat_prov.chat_model if chat_prov else None)
                )

                if chosen_prov is None or not chosen_model:
                    if job.job_type in ("vision_ocr", "ocr_only") and not ocr_provider.is_available:
                        raise RuntimeError(
                            "No Vision model configured. Assign an Image / Vision model in Settings → AI Providers."
                        )
                else:
                    v_base_url = str(chosen_prov.base_url)
                    v_model = str(chosen_model)
                    v_name = str(chosen_prov.name)
                    v_provider_type = str(chosen_prov.provider_type)
                    v_key = self._secret_store.decrypt(chosen_prov.encrypted_api_key)
                    is_local_ocr = bool(
                        chosen_prov.is_local or chosen_prov.provider_type in ("ollama", "lm_studio")
                    )
                    # Run up to 3 cloud Vision pages concurrently (~3-5x faster); keep local Ollama sequential
                    vision_max_workers = 1 if is_local_ocr else 3
                    # Give Vision models a generous 5-minute (300s) per-page window so dense math/diagrams never time out prematurely
                    v_timeout = max(int(chosen_prov.timeout_seconds or 300), 300)
                    allow_local = self._settings.ocr_allow_local_fallback
                    engine_label = (
                        f"Local Vision: {v_name} · {v_model}"
                        if is_local_ocr
                        else f"Vision: {v_name} · {v_model}"
                    )

                    def _cloud_ocr(img_path):
                        from app.document_processing.ocr.provider import OCRResult

                        if cancel_event.is_set():
                            raise InterruptedError("Stopped by user")

                        # 2-strike fail-fast circuit breaker (thread-safe across parallel Vision workers)
                        with vision_state_lock:
                            is_disabled = bool(vision_state["disabled"])
                            last_err_snap = vision_state["last_error"]
                        if is_disabled:
                            if allow_local and ocr_provider.is_available:
                                local_res = ocr_provider.extract_text(img_path)
                                local_res.warning = (
                                    f"Vision AI was unavailable; using local {ocr_provider.name}."
                                )
                                return local_res
                            return OCRResult(
                                text="",
                                confidence=None,
                                engine=f"vision:{v_model}",
                                available=True,
                                warning=(
                                    f"Vision AI ({v_name} · {v_model}) stopped after 2 consecutive failures: "
                                    f"{last_err_snap}"
                                ),
                            )

                        res = transcribe_page_with_vision(
                            img_path,
                            base_url=v_base_url,
                            api_key=v_key,
                            model=v_model,
                            timeout_seconds=v_timeout,
                            provider_type=v_provider_type,
                            cancel_event=cancel_event,
                        )
                        if cancel_event.is_set():
                            raise InterruptedError("Stopped by user")
                        if res.text:
                            with vision_state_lock:
                                vision_state["failures"] = 0
                            return res

                        with vision_state_lock:
                            vision_state["failures"] = int(vision_state["failures"]) + 1
                            vision_state["last_error"] = res.warning or "Vision AI returned empty text."
                            if int(vision_state["failures"]) >= 2:
                                vision_state["disabled"] = True

                        if allow_local and ocr_provider.is_available:
                            local_res = ocr_provider.extract_text(img_path)
                            if local_res.text:
                                local_res.warning = (
                                    f"Vision AI unavailable ({res.warning}); switched to local {ocr_provider.name}."
                                )
                                return local_res
                        return res

                    vision_ocr_fn = _cloud_ocr

                await self._update_state(
                    db,
                    job,
                    doc,
                    status="extracting",
                    progress=20,
                    message=f"Extracting with {engine_label}…",
                    engine_label=engine_label,
                )

                loop = asyncio.get_running_loop()
                extraction_done = threading.Event()
                # Snapshot scalar fields so worker thread never touches SQLAlchemy objects
                snap_job_id = str(job.id)
                snap_doc_id = str(doc.id)
                snap_doc_name = str(doc.original_filename)
                snap_emb_status = str(doc.embedding_status)
                snap_engine_label = engine_label

                def _emit_page_progress(current_page: int, total_pages: int) -> None:
                    if extraction_done.is_set() or self._stopping:
                        return
                    pct = 20 + int((current_page / max(1, total_pages)) * 38)
                    msg = f"Reading page {current_page} of {total_pages}…"
                    asyncio.run_coroutine_threadsafe(
                        event_hub.broadcast(
                            "job.updated",
                            {
                                "job_id": snap_job_id,
                                "document_id": snap_doc_id,
                                "document_name": snap_doc_name,
                                "status": "extracting",
                                "progress": pct,
                                "stage_message": msg,
                                "error_message": None,
                                "embedding_status": snap_emb_status,
                                "engine_label": snap_engine_label,
                                "page_current": current_page,
                                "page_total": total_pages,
                            },
                        ),
                        loop,
                    )

                try:
                    parsed = await asyncio.to_thread(
                        parse_document,
                        file_path=file_path,
                        file_ext=doc.file_ext,
                        document_id=doc.id,
                        data_dir=self._settings.data_dir,
                        assets_dir=self._settings.extracted_assets_dir,
                        ocr_provider=ocr_provider,
                        enable_docling=self._settings.enable_docling,
                        on_progress=_emit_page_progress,
                        vision_ocr_fn=vision_ocr_fn,
                        force_vision_all_pages=True,
                        smart_vision_hybrid=False,
                        cancel_event=cancel_event,
                        vision_max_workers=vision_max_workers,
                    )
                finally:
                    extraction_done.set()

                if cancel_event.is_set():
                    raise InterruptedError("Stopped by user")

                # Fail loudly & honestly if Vision AI is missing or died with 0 words (never fake completion)
                if (
                    vision_ocr_fn is None
                    and not ocr_provider.is_available
                    and doc.file_ext in ("pdf", "png", "jpg", "jpeg", "webp")
                    and parsed.word_count == 0
                ):
                    raise RuntimeError(
                        "No Vision model configured. ScoreOS converts every resource page to an image for Vision AI — "
                        "assign an Image / Vision model in Settings → AI Providers."
                    )

                if (
                    vision_ocr_fn is not None
                    and bool(vision_state["disabled"])
                    and not self._settings.ocr_allow_local_fallback
                    and parsed.word_count == 0
                ):
                    raise RuntimeError(
                        f"Vision model failed ({engine_label}): {vision_state['last_error']}"
                    )

                if job.job_type == "ocr_only":
                    replace_extracted_pages_only(db, doc, parsed, vector_store=self._vector_store)
                    stage_summary = (
                        f"Vision reading complete — {doc.word_count} word(s) across {doc.page_count} page(s) "
                        "(chunking & embeddings skipped)"
                    )
                    await self._update_state(
                        db,
                        job,
                        doc,
                        status="completed",
                        progress=100,
                        message=stage_summary,
                        engine_label=engine_label,
                    )
                    db.add(
                        ActivityLog(
                            event_type="document_ocr_only",
                            entity_type="document",
                            entity_id=doc.id,
                            subject_id=doc.subject_id,
                            title=f"Vision reading completed for {doc.original_filename}",
                            detail=stage_summary,
                        )
                    )
                    db.commit()
                    return

                await self._update_state(
                    db,
                    job,
                    doc,
                    status="chunking",
                    progress=60,
                    message=f"Building semantic chunks from {parsed.page_count} page(s)…",
                    engine_label=engine_label,
                )
                chunks = await asyncio.to_thread(
                    chunk_pages,
                    parsed.pages,
                    target_chars=self._settings.chunk_target_chars,
                    overlap_chars=self._settings.chunk_overlap_chars,
                    min_chars=self._settings.chunk_min_chars,
                )

                await self._update_state(
                    db, job, doc, status="indexing", progress=80, message=f"Indexing {len(chunks)} chunk(s) in SQLite FTS5…"
                )
                replace_extracted_content(
                    db, doc, parsed, chunks, vector_store=self._vector_store
                )

                # Generate embeddings only if configured (never faked)
                emb_status, emb_warn = await embed_document_chunks(
                    db,
                    doc,
                    vector_store=self._vector_store,
                    secret_store=self._secret_store,
                    fastembed_cache_dir=self._settings.indexes_dir / "models" / "fastembed",
                    allow_local_fallback=self._settings.allow_local_embedding_fallback,
                )
                if emb_warn:
                    warnings = json.loads(doc.warnings_json or "[]")
                    msg = (
                        f"Vector embedding skipped: {emb_warn}"
                        if emb_status == "failed"
                        else emb_warn
                    )
                    if msg not in warnings:
                        warnings.append(msg)
                        doc.warnings_json = json.dumps(warnings)
                        db.commit()

                elapsed_ms = int((time.monotonic() - t_job_start) * 1000)
                job.duration_ms = elapsed_ms
                doc.processing_ms = elapsed_ms
                stage_summary = (
                    f"Indexed {doc.chunk_count} chunk(s) across {doc.page_count} page(s)"
                    + (" + Qdrant vectors" if emb_status == "completed" else " (FTS5 keyword index)")
                    + f" · {elapsed_ms / 1000:.1f}s"
                )
                await self._update_state(
                    db, job, doc, status="completed", progress=100, message=stage_summary, engine_label=engine_label
                )

                db.add(
                    ActivityLog(
                        event_type="document_processed",
                        entity_type="document",
                        entity_id=doc.id,
                        subject_id=doc.subject_id,
                        title=f"Processed {doc.original_filename}",
                        detail=stage_summary,
                    )
                )
                db.commit()

            except InterruptedError:
                logger.info("Document processing stopped by user for %s", doc.id)
                job.status = "failed"
                job.progress = 0
                job.stage_message = "Stopped by user"
                job.error_message = "Stopped by user"
                job.completed_at = datetime.now(timezone.utc)
                if job.job_type != "embed_only":
                    if doc.page_count > 0 and doc.word_count > 0:
                        doc.status = "completed"
                        doc.progress = 100
                    else:
                        doc.status = "failed"
                        doc.progress = 0
                    doc.error_message = "Stopped by user"
                db.commit()
                await event_hub.broadcast(
                    "job.updated",
                    {
                        "job_id": job.id,
                        "document_id": doc.id,
                        "document_name": doc.original_filename,
                        "status": "failed",
                        "progress": 0,
                        "stage_message": "Stopped by user",
                        "error_message": "Stopped by user",
                        "embedding_status": doc.embedding_status,
                    },
                )
            except Exception as exc:
                logger.exception("Document processing failed for %s: %s", doc.id, exc)
                await self._update_state(
                    db,
                    job,
                    doc,
                    status="failed",
                    progress=0,
                    message="Processing failed",
                    error=str(exc),
                )
                db.add(
                    ActivityLog(
                        event_type="document_failed",
                        entity_type="document",
                        entity_id=doc.id,
                        subject_id=doc.subject_id,
                        title=f"Failed processing {doc.original_filename}",
                        detail=str(exc)[:300],
                    )
                )
                db.commit()
