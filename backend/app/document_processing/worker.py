from __future__ import annotations

import asyncio
import json
import logging
import shutil
import threading
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.ai.providers.capabilities import check_model_image_capability
from app.core.config import Settings
from app.core.events import event_hub
from app.core.secrets import SecretStore
from app.database.session import get_session_factory
from app.document_processing.chunking.semantic_chunker import chunk_pages
from app.document_processing.indexing.indexer import (
    embed_document_chunks,
    replace_extracted_content,
)
from app.document_processing.parsers.factory import parse_document
from app.document_processing.validators import resolve_safe_child
from app.document_processing.vision_client import VisionPageResult, transcribe_page_with_vision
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

    def schedule_pyq_auto_import(self, document_id: str) -> None:
        """Schedules a safe background PYQ auto-import when a completed Library doc becomes category='pyq'."""
        async def _runner() -> None:
            try:
                factory = get_session_factory()
                with factory() as db:
                    doc = db.query(Document).filter(Document.id == document_id).first()
                    if doc and doc.category == "pyq" and doc.subject_id and doc.status == "completed":
                        from app.services.pyq_parser_service import auto_import_pyq_from_document

                        await auto_import_pyq_from_document(
                            db,
                            doc,
                            settings=self._settings,
                            vector_store=self._vector_store,
                            secret_store=self._secret_store,
                            replace_existing=False,
                        )
            except Exception as exc:
                logger.warning("Background PYQ auto-import failed for %s: %s", document_id, exc)

        try:
            loop = asyncio.get_running_loop()
            loop.create_task(_runner())
        except RuntimeError:
            pass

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
            snap_job_id_outer = str(job.id)
            snap_doc_id_outer = str(doc.id)
            snap_doc_name_outer = str(doc.original_filename)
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
                vision_fn = None
                vision_state: dict[str, object] = {
                    "failures": 0,
                    "disabled": False,
                    "last_error": None,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "calls": 0,
                    "any_estimated": False,
                    "duration_ms": 0,
                    "provider_name": None,
                    "model": None,
                    "is_local": False,
                }
                vision_state_lock = threading.Lock()
                vision_max_workers = 1
                engine_label = "Direct text extraction (no Vision model)"
                vision_capability_note: str | None = None

                # Vision-first pipeline: check primary Image/Vision provider + optional user fallback provider.
                # For each candidate, verify image capability FIRST; if a provider lacks vision or fails
                # at runtime, automatically try the user's Vision fallback before direct embedded text extraction.
                from app.services.chat_service import get_fallback_provider

                img_prov = (
                    db.query(AIProviderConfig)
                    .filter(
                        AIProviderConfig.is_default_image.is_(True),
                        AIProviderConfig.is_enabled.is_(True),
                        AIProviderConfig.image_model.isnot(None),
                    )
                    .first()
                )
                fb_img_prov = get_fallback_provider(
                    db, "image", exclude_id=img_prov.id if img_prov else None
                )
                vision_raw_candidates: list[AIProviderConfig] = []
                if img_prov is not None and img_prov.image_model:
                    vision_raw_candidates.append(img_prov)
                if fb_img_prov is not None and fb_img_prov.image_model:
                    vision_raw_candidates.append(fb_img_prov)

                verified_candidates: list[dict[str, object]] = []
                skipped_reasons: list[str] = []
                for idx_c, cand in enumerate(vision_raw_candidates):
                    c_base_url = str(cand.base_url)
                    c_model = str(cand.image_model)
                    c_name = str(cand.name)
                    c_provider_type = str(cand.provider_type)
                    c_key = self._secret_store.decrypt(cand.encrypted_api_key)
                    c_local = bool(cand.is_local or cand.provider_type in ("ollama", "lm_studio"))

                    await self._update_state(
                        db,
                        job,
                        doc,
                        status="extracting",
                        progress=16,
                        message=(
                            f"Checking image capability for {c_model}…"
                            if idx_c == 0
                            else f"Primary unavailable — checking fallback {c_model}…"
                        ),
                    )
                    cap = await asyncio.to_thread(
                        check_model_image_capability,
                        base_url=c_base_url,
                        api_key=c_key,
                        model=c_model,
                        provider_type=c_provider_type,
                    )
                    if cap.capable is False:
                        skipped_reasons.append(f"'{c_model}' ({c_name}): {cap.reason}")
                        logger.info(
                            "Skipping Vision candidate %s (%s) for %s: %s",
                            c_model,
                            c_name,
                            doc.original_filename,
                            cap.reason,
                        )
                        continue
                    verified_candidates.append(
                        {
                            "base_url": c_base_url,
                            "model": c_model,
                            "name": c_name,
                            "provider_type": c_provider_type,
                            "api_key": c_key,
                            "is_local": c_local,
                            "timeout": max(int(cand.timeout_seconds or 300), 300),
                            "failures": 0,
                            "disabled": False,
                            "last_error": None,
                        }
                    )

                if not verified_candidates and skipped_reasons:
                    vision_fn = None
                    engine_label = "Direct text extraction (model is text-only)"
                    verb = "does not support" if len(skipped_reasons) == 1 else "do not support"
                    vision_capability_note = (
                        f"Vision AI skipped because configured model {verb} image input "
                        f"({'; '.join(skipped_reasons)}) — extracted embedded text directly."
                    )
                elif verified_candidates:
                    primary_cand = verified_candidates[0]
                    if skipped_reasons:
                        vision_capability_note = (
                            f"Primary Vision skipped ({'; '.join(skipped_reasons)}); "
                            f"switched to fallback '{primary_cand['name']} · {primary_cand['model']}'."
                        )
                    vision_max_workers = 1 if bool(primary_cand["is_local"]) else 6
                    engine_label = (
                        f"Local Vision: {primary_cand['name']} · {primary_cand['model']}"
                        if bool(primary_cand["is_local"])
                        else f"Vision: {primary_cand['name']} · {primary_cand['model']}"
                    )

                    shared_vision_client: httpx.Client | None = None
                    if not bool(primary_cand["is_local"]):
                        shared_vision_client = httpx.Client(
                            limits=httpx.Limits(max_connections=16, max_keepalive_connections=10),
                        )

                    def _call_vision(img_path):
                        if cancel_event.is_set():
                            raise InterruptedError("Stopped by user")

                        last_res: VisionPageResult | None = None
                        for c_info in verified_candidates:
                            with vision_state_lock:
                                if bool(c_info["disabled"]):
                                    continue

                            res = transcribe_page_with_vision(
                                img_path,
                                base_url=str(c_info["base_url"]),
                                api_key=c_info["api_key"],  # type: ignore[arg-type]
                                model=str(c_info["model"]),
                                timeout_seconds=int(c_info["timeout"]),
                                provider_type=str(c_info["provider_type"]),
                                cancel_event=cancel_event,
                                http_client=shared_vision_client if not bool(c_info["is_local"]) else None,
                            )
                            if cancel_event.is_set():
                                raise InterruptedError("Stopped by user")
                            if res.text:
                                with vision_state_lock:
                                    c_info["failures"] = 0
                                    vision_state["failures"] = 0
                                    vision_state["calls"] = int(vision_state["calls"]) + 1
                                    vision_state["input_tokens"] = int(vision_state["input_tokens"]) + int(res.input_tokens or 0)
                                    vision_state["output_tokens"] = int(vision_state["output_tokens"]) + int(res.output_tokens or 0)
                                    if res.tokens_estimated:
                                        vision_state["any_estimated"] = True
                                    vision_state["provider_name"] = str(c_info["name"])
                                    vision_state["model"] = str(c_info["model"])
                                    vision_state["is_local"] = bool(c_info["is_local"])
                                return res

                            last_res = res
                            with vision_state_lock:
                                c_info["failures"] = int(c_info["failures"]) + 1
                                c_info["last_error"] = res.warning or "Vision AI returned empty text."
                                if res.image_unsupported or int(c_info["failures"]) >= 2:
                                    c_info["disabled"] = True
                                vision_state["last_error"] = c_info["last_error"]
                                if all(bool(x["disabled"]) for x in verified_candidates):
                                    vision_state["disabled"] = True
                            # Continue immediately to user's fallback Vision candidate if available!

                        if last_res is not None:
                            return last_res
                        with vision_state_lock:
                            last_err_snap = vision_state["last_error"]
                        return VisionPageResult(
                            text="",
                            engine=f"vision:{primary_cand['model']}",
                            warning=f"Vision AI stopped: {last_err_snap}",
                        )

                    vision_fn = _call_vision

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

                def _emit_page_progress(
                    current_page: int,
                    total_pages: int,
                    *,
                    message: str | None = None,
                    progress: int | None = None,
                ) -> None:
                    if extraction_done.is_set() or self._stopping:
                        return
                    pct = progress if progress is not None else 20 + int((current_page / max(1, total_pages)) * 38)
                    msg = message or f"Reading page {current_page} of {total_pages}…"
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
                        on_progress=_emit_page_progress,
                        vision_fn=vision_fn,
                        cancel_event=cancel_event,
                        vision_max_workers=vision_max_workers,
                    )
                finally:
                    extraction_done.set()
                    if "shared_vision_client" in locals() and shared_vision_client is not None:
                        try:
                            shared_vision_client.close()
                        except Exception:
                            pass

                if cancel_event.is_set():
                    raise InterruptedError("Stopped by user")

                if vision_capability_note and vision_capability_note not in parsed.warnings:
                    parsed.warnings.insert(0, vision_capability_note)

                if int(vision_state.get("calls") or 0) > 0:
                    try:
                        from app.services.usage_stats_service import record_usage_event

                        v_inp = int(vision_state["input_tokens"])
                        v_out = int(vision_state["output_tokens"])
                        record_usage_event(
                            db,
                            purpose="vision_page",
                            provider_name=str(vision_state["provider_name"] or "Vision AI"),
                            model=str(vision_state["model"] or "vision"),
                            is_local=bool(vision_state["is_local"]),
                            subject_id=doc.subject_id,
                            input_tokens=v_inp,
                            output_tokens=v_out,
                            total_tokens=v_inp + v_out,
                            tokens_estimated=bool(vision_state["any_estimated"]),
                            duration_ms=int((time.monotonic() - t_job_start) * 1000),
                            commit=False,
                        )
                    except Exception:
                        pass

                # Fail honestly only when zero readable text could be extracted by Vision OR direct fallback
                if parsed.word_count == 0 and doc.file_ext in ("pdf", "png", "jpg", "jpeg", "webp"):
                    if vision_capability_note:
                        raise RuntimeError(
                            f"{vision_capability_note} No embedded text was found in this file, so assign a "
                            "vision-capable model in Settings → AI Providers."
                        )
                    if vision_fn is None:
                        raise RuntimeError(
                            "No Vision model configured and no embedded text found in this file. "
                            "Assign an Image / Vision model in Settings → AI Providers."
                        )
                    if bool(vision_state["disabled"]):
                        raise RuntimeError(
                            f"Vision model failed ({engine_label}) and no embedded text was found: "
                            f"{vision_state['last_error']}"
                        )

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

                # Auto-import into PYQ Intelligence when uploaded to Library as category='pyq' with a subject
                if doc.category == "pyq" and doc.subject_id and not cancel_event.is_set():
                    try:
                        from app.services.pyq_parser_service import auto_import_pyq_from_document

                        await auto_import_pyq_from_document(
                            db,
                            doc,
                            settings=self._settings,
                            vector_store=self._vector_store,
                            secret_store=self._secret_store,
                            replace_existing=(job.job_type == "reprocess"),
                        )
                    except Exception as pyq_exc:
                        logger.warning(
                            "Auto-import to PYQ Intelligence skipped for %s: %s",
                            doc.original_filename,
                            pyq_exc,
                        )

            except InterruptedError:
                logger.info("Document processing stopped by user for %s", snap_doc_id_outer)
                db.rollback()
                live_doc = db.query(Document).filter(Document.id == snap_doc_id_outer).first()
                live_job = db.query(ProcessingJob).filter(ProcessingJob.id == snap_job_id_outer).first()
                if live_doc is None or live_job is None:
                    return
                live_job.status = "failed"
                live_job.progress = 0
                live_job.stage_message = "Stopped by user"
                live_job.error_message = "Stopped by user"
                live_job.completed_at = datetime.now(timezone.utc)
                if live_job.job_type != "embed_only":
                    if live_doc.page_count > 0 and live_doc.word_count > 0:
                        live_doc.status = "completed"
                        live_doc.progress = 100
                    else:
                        live_doc.status = "failed"
                        live_doc.progress = 0
                    live_doc.error_message = "Stopped by user"
                db.commit()
                await event_hub.broadcast(
                    "job.updated",
                    {
                        "job_id": live_job.id,
                        "document_id": live_doc.id,
                        "document_name": live_doc.original_filename,
                        "status": "failed",
                        "progress": 0,
                        "stage_message": "Stopped by user",
                        "error_message": "Stopped by user",
                        "embedding_status": live_doc.embedding_status,
                    },
                )
            except Exception as exc:
                logger.exception("Document processing failed for %s: %s", snap_doc_id_outer, exc)
                db.rollback()
                live_doc = db.query(Document).filter(Document.id == snap_doc_id_outer).first()
                live_job = db.query(ProcessingJob).filter(ProcessingJob.id == snap_job_id_outer).first()
                if live_doc is None or live_job is None:
                    return
                await self._update_state(
                    db,
                    live_job,
                    live_doc,
                    status="failed",
                    progress=0,
                    message="Processing failed",
                    error=str(exc),
                )
                db.add(
                    ActivityLog(
                        event_type="document_failed",
                        entity_type="document",
                        entity_id=live_doc.id,
                        subject_id=live_doc.subject_id,
                        title=f"Failed processing {live_doc.original_filename}",
                        detail=str(exc)[:300],
                    )
                )
                db.commit()
