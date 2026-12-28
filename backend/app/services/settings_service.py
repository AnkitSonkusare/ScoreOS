from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.session import run_integrity_check
from app.models.document import Document, DocumentChunk
from app.models.academic import Subject
from app.models.system import ActivityLog, AppSetting, LearnerProfile
from app.rag.vector_store import QdrantLocalAdapter
from app.schemas.system import (
    BackupOut,
    GeneralSettings,
    LearnerProfileOut,
    LearnerProfileUpdate,
    SettingsResponse,
    StorageStatsOut,
)


def log_activity(
    db: Session,
    *,
    event_type: str,
    title: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    subject_id: str | None = None,
    detail: str | None = None,
) -> None:
    db.add(
        ActivityLog(
            event_type=event_type,
            title=title,
            entity_type=entity_type,
            entity_id=entity_id,
            subject_id=subject_id,
            detail=detail,
        )
    )


def ensure_defaults(db: Session) -> None:
    if db.query(LearnerProfile).filter(LearnerProfile.id == "default").first() is None:
        db.add(LearnerProfile(id="default"))
    if db.query(AppSetting).filter(AppSetting.key == "general").first() is None:
        db.add(AppSetting(key="general", value_json=GeneralSettings().model_dump_json()))
    db.commit()


def get_general_settings(db: Session) -> GeneralSettings:
    row = db.query(AppSetting).filter(AppSetting.key == "general").first()
    if row is None:
        return GeneralSettings()
    try:
        return GeneralSettings(**json.loads(row.value_json))
    except Exception:
        return GeneralSettings()


def get_learner_profile(db: Session) -> LearnerProfile:
    row = db.query(LearnerProfile).filter(LearnerProfile.id == "default").first()
    if row is None:
        row = LearnerProfile(id="default")
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def get_settings_response(db: Session) -> SettingsResponse:
    general = get_general_settings(db)
    profile = get_learner_profile(db)
    return SettingsResponse(
        general=general,
        learner_profile=LearnerProfileOut(
            display_name=profile.display_name,
            preferred_language=profile.preferred_language,
            secondary_language=profile.secondary_language,
            english_proficiency=getattr(profile, "english_proficiency", "comfortable") or "comfortable",
            existing_knowledge_level=getattr(profile, "existing_knowledge_level", "mixed") or "mixed",
            explanation_complexity=profile.explanation_complexity,
            learning_pace=profile.learning_pace,
            teaching_style=profile.teaching_style,
            exam_orientation=profile.exam_orientation,
            default_teaching_mode=getattr(profile, "default_teaching_mode", "auto") or "auto",
            academic_goals=getattr(profile, "academic_goals", None),
            subject_interests=getattr(profile, "subject_interests", None),
            global_target_marks=getattr(profile, "global_target_marks", None),
            adaptive_enabled=bool(getattr(profile, "adaptive_enabled", True)),
            auto_exam_urgency=bool(getattr(profile, "auto_exam_urgency", True)),
            llm_gap_extractor_enabled=bool(getattr(profile, "llm_gap_extractor_enabled", False)),
            updated_at=profile.updated_at,
        ),
    )


def update_settings(
    db: Session,
    *,
    general_patch: dict | None = None,
    profile_patch: LearnerProfileUpdate | None = None,
) -> SettingsResponse:
    if general_patch:
        current = get_general_settings(db).model_dump()
        for key, value in general_patch.items():
            if key in current:
                current[key] = value
        validated = GeneralSettings(**current)
        row = db.query(AppSetting).filter(AppSetting.key == "general").first()
        if row is None:
            db.add(AppSetting(key="general", value_json=validated.model_dump_json()))
        else:
            row.value_json = validated.model_dump_json()

    if profile_patch:
        profile = get_learner_profile(db)
        data = profile_patch.model_dump(exclude_unset=True)
        for key, value in data.items():
            setattr(profile, key, value)

    db.commit()
    return get_settings_response(db)


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def get_storage_stats(
    db: Session,
    settings: Settings,
    vector_store: QdrantLocalAdapter,
) -> StorageStatsOut:
    db_bytes = settings.sqlite_path.stat().st_size if settings.sqlite_path.exists() else 0
    uploads_bytes = _dir_size_bytes(settings.uploads_dir)
    assets_bytes = _dir_size_bytes(settings.extracted_assets_dir)
    qdrant_bytes = _dir_size_bytes(settings.qdrant_dir)
    backups_bytes = _dir_size_bytes(settings.backups_dir)

    from app.rag.embeddings.local_embedder import (
        is_fastembed_available,
        is_fastembed_model_cached,
    )

    return StorageStatsOut(
        data_dir=str(settings.data_dir),
        database_path=str(settings.sqlite_path),
        uploads_dir=str(settings.uploads_dir),
        qdrant_dir=str(settings.qdrant_dir),
        backups_dir=str(settings.backups_dir),
        database_bytes=db_bytes,
        uploads_bytes=uploads_bytes,
        assets_bytes=assets_bytes,
        qdrant_bytes=qdrant_bytes,
        backups_bytes=backups_bytes,
        total_bytes=db_bytes + uploads_bytes + assets_bytes + qdrant_bytes + backups_bytes,
        subjects_count=db.query(Subject).count(),
        documents_count=db.query(Document).count(),
        chunks_count=db.query(DocumentChunk).count(),
        embedded_chunks_count=db.query(DocumentChunk).filter(DocumentChunk.is_embedded.is_(True)).count(),
        vector_store_status=vector_store.status,
        local_embedding_available=is_fastembed_available(),
        local_embedding_cached=is_fastembed_model_cached(settings.indexes_dir / "models" / "fastembed"),
    )


def create_local_backup(settings: Settings, db: Session) -> BackupOut:
    """Packages SQLite database, uploads, and extracted assets into a local ZIP backup.

    Explicitly excludes ``data/config/secret.key`` so encryption keys are never bundled in exports.
    """
    settings.backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"scoreos_backup_{ts}.zip"
    backup_path = settings.backups_dir / filename

    # Checkpoint SQLite WAL so copied DB file is consistent
    try:
        from sqlalchemy import text

        db.execute(text("PRAGMA wal_checkpoint(PASSIVE)"))
    except Exception:
        pass

    with zipfile.ZipFile(backup_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if settings.sqlite_path.exists():
            zf.write(settings.sqlite_path, arcname="database/scoreos.db")
        for folder_name, folder_path in (
            ("uploads", settings.uploads_dir),
            ("extracted_assets", settings.extracted_assets_dir),
        ):
            if folder_path.exists():
                for item in folder_path.rglob("*"):
                    if item.is_file():
                        rel = item.relative_to(folder_path).as_posix()
                        zf.write(item, arcname=f"{folder_name}/{rel}")

    stat = backup_path.stat()
    return BackupOut(
        filename=filename,
        size_bytes=stat.st_size,
        created_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
        download_url=f"/api/v1/storage/backups/{filename}",
    )


def list_local_backups(settings: Settings) -> list[BackupOut]:
    if not settings.backups_dir.exists():
        return []
    items: list[BackupOut] = []
    for path in sorted(settings.backups_dir.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        stat = path.stat()
        items.append(
            BackupOut(
                filename=path.name,
                size_bytes=stat.st_size,
                created_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
                download_url=f"/api/v1/storage/backups/{path.name}",
            )
        )
    return items


def delete_local_backup(settings: Settings, filename: str) -> None:
    from app.core.exceptions import NotFoundError
    from app.document_processing.validators import resolve_safe_child

    target = resolve_safe_child(settings.backups_dir, filename)
    if not target.is_file() or target.suffix.lower() != ".zip":
        raise NotFoundError("Backup", filename)
    target.unlink(missing_ok=True)


def wipe_all_data(
    db: Session,
    settings: Settings,
    vector_store: QdrantLocalAdapter,
    *,
    keep_providers: bool = True,
) -> dict[str, object]:
    """Wipes all user academic data, documents, chats, indexes, and backups locally.

    Optionally preserves encrypted AI provider configs so keys aren't lost.
    """
    import shutil
    from sqlalchemy import text
    from app.database.fts import ensure_fts_table
    from app.models.academic import Semester, Subject, SyllabusTopic, SyllabusUnit
    from app.models.chat import (
        AIProviderConfig,
        Conversation,
        Message,
        MessageAttachment,
        MessageCitation,
    )
    from app.models.document import (
        Document,
        DocumentAsset,
        DocumentChunk,
        DocumentPage,
        ProcessingJob,
    )
    from app.models.adaptive import (
        AdaptationSuggestion,
        KnowledgeGap,
        LearningSignal,
        SubjectLearningProfile,
        UsageEvent,
    )
    from app.models.pyq import (
        PyqAnalyticsSnapshot,
        PyqAttempt,
        PyqCluster,
        PyqDuplicatePair,
        PyqInsightsCache,
        PyqMappingHistory,
        PyqPaper,
        PyqQuestion,
        PyqQuestionTopic,
    )
    from app.models.system import ActivityLog
    from app.services.pyq_service import invalidate_paper_audit_cache

    # Clear relational tables in safe dependency order
    for model in (
        PyqAttempt,
        PyqQuestionTopic,
        PyqMappingHistory,
        PyqDuplicatePair,
        PyqAnalyticsSnapshot,
        PyqInsightsCache,
        PyqQuestion,
        PyqCluster,
        PyqPaper,
        LearningSignal,
        AdaptationSuggestion,
        KnowledgeGap,
        SubjectLearningProfile,
        UsageEvent,
        MessageCitation,
        MessageAttachment,
        Message,
        Conversation,
        ProcessingJob,
        DocumentChunk,
        DocumentAsset,
        DocumentPage,
        Document,
        SyllabusTopic,
        SyllabusUnit,
        Subject,
        Semester,
        ActivityLog,
    ):
        db.query(model).delete()
    if not keep_providers:
        db.query(AIProviderConfig).delete()

    ensure_fts_table(db)
    try:
        db.execute(text("DELETE FROM document_chunks_fts"))
    except Exception:
        pass
    db.commit()
    invalidate_paper_audit_cache()

    # Reset local vector store collection cleanly
    try:
        vector_store.reset_collection()
        vector_store.reset_pyq_collections()
    except Exception:
        try:
            # Fallback: recreate qdrant directory contents safely
            if vector_store.is_available and hasattr(vector_store, "_client") and vector_store._client:
                for col in vector_store._client.get_collections().collections:
                    vector_store._client.delete_collection(col.name)
        except Exception:
            pass

    # Clear uploaded files, processed outputs, extracted assets, and backups
    for folder in (
        settings.uploads_dir,
        settings.processed_dir,
        settings.extracted_assets_dir,
        settings.backups_dir,
    ):
        if folder.exists():
            for child in folder.iterdir():
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
        folder.mkdir(parents=True, exist_ok=True)

    return {"ok": True, "kept_providers": keep_providers}


def check_storage_integrity(db: Session) -> dict[str, object]:
    return run_integrity_check(db)
