from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import AppContext, get_ctx
from app.core.exceptions import NotFoundError, ScoreOSError
from app.database.session import get_db
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.document import Document
from app.models.pyq import PyqPaper
from app.schemas.pyq import (
    PyqAnalyticsOut,
    PyqAttemptCreate,
    PyqAttemptOut,
    PyqAuditRequest,
    PyqAuditResponse,
    PyqCommitRequest,
    PyqDraftOut,
    PyqPaperOut,
    PyqQuestionOut,
    PyqQuestionUpdate,
    PyqRefineRequest,
)
from app.schemas.pyq_coach import GamePlanOut, PyqCoachOut
from app.schemas.pyq_intelligence import (
    PyqDuplicatePairOut,
    PyqExamIntelligenceOut,
    PyqIntelligenceOverviewOut,
    PyqMappingHistoryOut,
    PyqPaperVerificationOut,
    PyqReviewQueueItem,
    PyqReviewUpdateRequest,
    PyqSetMappingsRequest,
    PyqTopicMappingOut,
)
from app.services import pyq_analytics_service, pyq_parser_service, pyq_service
from app.services.pyq import (
    coach as pyq_coach,
    dedup as pyq_dedup,
    extractor as pyq_extractor,
    intelligence as pyq_intelligence,
    mapper as pyq_mapper,
    strategy as pyq_strategy,
)
from app.services.pyq_validator import audit_pyq_draft, auto_repair_pyq_draft

router = APIRouter(prefix="/pyq", tags=["pyq_intelligence"])


@router.post("/import/preview", response_model=PyqDraftOut)
async def preview_import(
    subject_id: str = Form(...),
    document_id: str | None = Form(None),
    raw_text: str | None = Form(None),
    title_hint: str | None = Form(None),
    auto_refine: bool = Form(True),
    job_id: str | None = Form(None),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> PyqDraftOut:
    return await pyq_parser_service.preview_pyq_import(
        db,
        subject_id=subject_id,
        settings=ctx.settings,
        secret_store=ctx.secret_store,
        document_id=document_id or None,
        raw_text=raw_text or None,
        upload=file,
        title_hint=title_hint or None,
        auto_refine=auto_refine,
        job_id=job_id or None,
    )


@router.post("/import/refine", response_model=PyqDraftOut)
async def refine_import(
    payload: PyqRefineRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> PyqDraftOut:
    return await pyq_parser_service.refine_pyq_draft_with_ai(
        db,
        subject_id=payload.subject_id,
        raw_text=payload.raw_text,
        exam_name=payload.exam_name,
        exam_year=payload.exam_year,
        secret_store=ctx.secret_store,
        job_id=payload.job_id,
    )


@router.post("/import/audit", response_model=PyqAuditResponse)
def audit_import(
    payload: PyqAuditRequest,
    db: Session = Depends(get_db),
) -> PyqAuditResponse:
    sname = db.query(Subject.name).filter(Subject.id == payload.subject_id).scalar() or ""
    units = db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == payload.subject_id).all()
    topics = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == payload.subject_id).all()
    draft = PyqDraftOut(
        subject_id=payload.subject_id,
        title=payload.title or "",
        exam_name=payload.exam_name,
        exam_year=payload.exam_year,
        total_marks=payload.total_marks,
        raw_text=payload.raw_text or "",
        questions=payload.questions,
    )
    if payload.auto_fix:
        repaired, meta = auto_repair_pyq_draft(draft, subject_name=str(sname), units=units, topics=topics)
        repaired.auto_fixes = meta["fixes_applied"]
        return PyqAuditResponse(
            draft=repaired,
            fixes_applied=meta["fixes_applied"],
            merges_done=int(meta["merges_done"]),
        )
    draft.audit_issues = audit_pyq_draft(draft, subject_name=str(sname), topics=topics)
    return PyqAuditResponse(draft=draft, fixes_applied=[], merges_done=0)


@router.post("/import/commit")
async def commit_import(
    payload: PyqCommitRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, object]:
    return await pyq_parser_service.commit_pyq_paper(
        db,
        payload,
        vector_store=ctx.vector_store,
        secret_store=ctx.secret_store,
        job_id=payload.job_id,
        replace_same_doc=True,
        target_paper_id=payload.target_paper_id,
    )


@router.post("/papers/{paper_id}/reimport")
async def reimport_paper(
    paper_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, object]:
    paper = db.query(PyqPaper).filter(PyqPaper.id == paper_id).first()
    if not paper:
        raise NotFoundError("PYQ paper", paper_id)
    if not paper.document_id:
        raise ScoreOSError(
            "This paper has no linked Library file to re-import from.",
            code="pyq_no_linked_doc",
        )
    doc = db.query(Document).filter(Document.id == paper.document_id).first()
    if not doc:
        raise NotFoundError("Document", paper.document_id)
    res = await pyq_parser_service.auto_import_pyq_from_document(
        db,
        doc,
        settings=ctx.settings,
        vector_store=ctx.vector_store,
        secret_store=ctx.secret_store,
        replace_existing=True,
        target_paper_id=paper.id,
    )
    if not res:
        raise ScoreOSError("Could not extract any questions from the linked file.", code="pyq_empty")
    return res


@router.post("/papers/{paper_id}/auto-repair")
async def auto_repair_paper(
    paper_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, object]:
    return await pyq_parser_service.auto_repair_saved_paper(
        db,
        paper_id,
        vector_store=ctx.vector_store,
        secret_store=ctx.secret_store,
    )


@router.get("/papers", response_model=list[PyqPaperOut])
def list_papers(
    subject_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> list[PyqPaperOut]:
    return pyq_service.list_papers(db, subject_id=subject_id)


@router.delete("/papers/{paper_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_paper(
    paper_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> None:
    await pyq_service.delete_paper(db, paper_id, vector_store=ctx.vector_store, secret_store=ctx.secret_store)


@router.get("/questions", response_model=list[PyqQuestionOut])
def list_questions(
    subject_id: str | None = Query(None),
    paper_id: str | None = Query(None),
    unit_id: str | None = Query(None),
    topic_id: str | None = Query(None),
    exam_year: int | None = Query(None),
    question_type: str | None = Query(None),
    min_marks: float | None = Query(None),
    max_marks: float | None = Query(None),
    repeats_only: bool = Query(False),
    flagged_only: bool = Query(False),
    search: str | None = Query(None),
    db: Session = Depends(get_db),
) -> list[PyqQuestionOut]:
    return pyq_service.list_questions(
        db,
        subject_id=subject_id,
        paper_id=paper_id,
        unit_id=unit_id,
        topic_id=topic_id,
        exam_year=exam_year,
        question_type=question_type,
        min_marks=min_marks,
        max_marks=max_marks,
        repeats_only=repeats_only,
        flagged_only=flagged_only,
        search=search,
    )


@router.patch("/questions/{question_id}", response_model=PyqQuestionOut)
async def update_question(
    question_id: str,
    payload: PyqQuestionUpdate,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> PyqQuestionOut:
    return await pyq_service.update_question(
        db,
        question_id,
        payload,
        vector_store=ctx.vector_store,
        secret_store=ctx.secret_store,
    )


@router.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_question(
    question_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> None:
    await pyq_service.delete_question(
        db,
        question_id,
        vector_store=ctx.vector_store,
        secret_store=ctx.secret_store,
    )


@router.post("/questions/{question_id}/attempts", response_model=PyqAttemptOut)
def create_attempt(
    question_id: str,
    payload: PyqAttemptCreate,
    db: Session = Depends(get_db),
) -> PyqAttemptOut:
    return pyq_service.record_attempt(db, question_id, payload)


@router.get("/analytics", response_model=PyqAnalyticsOut)
def get_analytics(
    subject_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> PyqAnalyticsOut:
    return pyq_analytics_service.get_pyq_analytics(db, subject_id=subject_id)


@router.post("/subjects/{subject_id}/recluster")
async def recluster_subject(
    subject_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, int]:
    return await pyq_service.recluster_subject(
        db, subject_id, vector_store=ctx.vector_store, secret_store=ctx.secret_store
    )


# --- 9-Engine Exam Intelligence Endpoints ---


@router.get("/review-queue", response_model=list[PyqReviewQueueItem])
def get_review_queue(
    subject_id: str | None = Query(None),
    paper_id: str | None = Query(None),
    status_filter: str = Query("needs_review", alias="status"),
    db: Session = Depends(get_db),
) -> list[PyqReviewQueueItem]:
    return pyq_extractor.get_review_queue(
        db, subject_id=subject_id, paper_id=paper_id, status_filter=status_filter
    )


@router.patch("/review/{question_id}")
def review_question(
    question_id: str,
    payload: PyqReviewUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return pyq_extractor.apply_question_review(db, question_id, payload)


@router.post("/papers/{paper_id}/verify", response_model=PyqPaperVerificationOut)
def verify_paper(
    paper_id: str,
    db: Session = Depends(get_db),
) -> PyqPaperVerificationOut:
    return pyq_extractor.verify_entire_paper(db, paper_id)


@router.get("/questions/{question_id}/mappings", response_model=list[PyqTopicMappingOut])
def get_question_mappings(
    question_id: str,
    db: Session = Depends(get_db),
) -> list[PyqTopicMappingOut]:
    return pyq_mapper.get_question_mappings(db, question_id)


@router.put("/questions/{question_id}/mappings", response_model=list[PyqTopicMappingOut])
def set_question_mappings(
    question_id: str,
    payload: PyqSetMappingsRequest,
    db: Session = Depends(get_db),
) -> list[PyqTopicMappingOut]:
    return pyq_mapper.set_manual_mappings(db, question_id, payload.mappings, note=payload.note)


@router.get("/questions/{question_id}/mapping-history", response_model=list[PyqMappingHistoryOut])
def get_question_mapping_history(
    question_id: str,
    db: Session = Depends(get_db),
) -> list[PyqMappingHistoryOut]:
    return pyq_mapper.get_mapping_history(db, question_id)


@router.post("/subjects/{subject_id}/auto-map")
def auto_map_subject(
    subject_id: str,
    paper_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    return pyq_mapper.auto_map_subject_questions(db, subject_id, paper_id=paper_id)


@router.get("/duplicates", response_model=list[PyqDuplicatePairOut])
def list_duplicates(
    subject_id: str | None = Query(None),
    verified_only: bool = Query(False),
    db: Session = Depends(get_db),
) -> list[PyqDuplicatePairOut]:
    return pyq_dedup.list_duplicate_pairs(db, subject_id=subject_id, verified_only=verified_only)


@router.get("/intelligence/overview", response_model=PyqIntelligenceOverviewOut)
def get_intelligence_overview(
    subject_id: str | None = Query(None),
    verified_only: bool = Query(False),
    available_study_hours: float | None = Query(None, ge=0, le=500),
    db: Session = Depends(get_db),
) -> PyqIntelligenceOverviewOut:
    return pyq_strategy.build_intelligence_overview(
        db,
        subject_id=subject_id,
        verified_only=verified_only,
        available_study_hours=available_study_hours,
    )


@router.post("/intelligence/explain", response_model=PyqExamIntelligenceOut)
async def explain_intelligence(
    subject_id: str = Query(...),
    verified_only: bool = Query(False),
    force_refresh: bool = Query(False),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> PyqExamIntelligenceOut:
    return await pyq_intelligence.generate_exam_intelligence(
        db,
        subject_id=subject_id,
        secret_store=ctx.secret_store,
        verified_only=verified_only,
        force_refresh=force_refresh,
    )


@router.get("/intelligence/coach", response_model=PyqCoachOut)
def get_pyq_coach(
    subject_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> PyqCoachOut:
    return pyq_coach.build_pyq_coach(db, subject_id=subject_id)


@router.post("/intelligence/game-plan", response_model=GamePlanOut)
async def create_game_plan(
    subject_id: str = Query(...),
    force_refresh: bool = Query(False),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> GamePlanOut:
    return await pyq_coach.generate_game_plan(
        db,
        subject_id=subject_id,
        secret_store=ctx.secret_store,
        force_refresh=force_refresh,
    )
