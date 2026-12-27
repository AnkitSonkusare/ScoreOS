from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import AppContext, get_ctx
from app.database.session import get_db
from app.schemas.adaptive import (
    AdaptationSuggestionOut,
    AdaptiveOverviewOut,
    AdaptiveProfileOut,
    AdaptiveProfileUpdate,
    AdaptiveResetRequest,
    AdaptiveResetResult,
    KnowledgeGapCreate,
    KnowledgeGapOut,
    KnowledgeGapUpdate,
    SignalActionResult,
    SignalCreate,
    SubjectProfileOut,
    SubjectProfileUpsert,
    UsageStatsOut,
)
from app.services import adaptive_service, usage_stats_service

router = APIRouter(tags=["adaptive_and_stats"])


# ---- Adaptive AI Learning Agent ----

@router.get("/adaptive/overview", response_model=AdaptiveOverviewOut)
def get_adaptive_overview(
    subject_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> AdaptiveOverviewOut:
    return adaptive_service.get_adaptive_overview(db, subject_id=subject_id)


@router.patch("/adaptive/profile", response_model=AdaptiveProfileOut)
def update_adaptive_profile(
    payload: AdaptiveProfileUpdate,
    db: Session = Depends(get_db),
) -> AdaptiveProfileOut:
    return adaptive_service.update_adaptive_profile(db, payload)


@router.put("/adaptive/subjects/{subject_id}", response_model=SubjectProfileOut)
def upsert_subject_profile(
    subject_id: str,
    payload: SubjectProfileUpsert,
    db: Session = Depends(get_db),
) -> SubjectProfileOut:
    return adaptive_service.upsert_subject_profile(db, subject_id, payload)


@router.delete("/adaptive/subjects/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subject_profile(subject_id: str, db: Session = Depends(get_db)) -> None:
    adaptive_service.delete_subject_profile(db, subject_id)


@router.post("/adaptive/suggestions/{suggestion_id}/apply", response_model=AdaptationSuggestionOut)
def apply_suggestion(suggestion_id: str, db: Session = Depends(get_db)) -> AdaptationSuggestionOut:
    return adaptive_service.apply_suggestion(db, suggestion_id)


@router.post("/adaptive/suggestions/{suggestion_id}/dismiss", response_model=AdaptationSuggestionOut)
def dismiss_suggestion(suggestion_id: str, db: Session = Depends(get_db)) -> AdaptationSuggestionOut:
    return adaptive_service.dismiss_suggestion(db, suggestion_id)


@router.get("/adaptive/gaps", response_model=list[KnowledgeGapOut])
def list_gaps(
    subject_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    gap_type: str | None = Query(None),
    db: Session = Depends(get_db),
) -> list[KnowledgeGapOut]:
    return adaptive_service.list_knowledge_gaps(
        db, subject_id=subject_id, status=status_filter, gap_type=gap_type
    )


@router.post("/adaptive/gaps", response_model=KnowledgeGapOut, status_code=status.HTTP_201_CREATED)
def create_gap(payload: KnowledgeGapCreate, db: Session = Depends(get_db)) -> KnowledgeGapOut:
    return adaptive_service.create_manual_gap(db, payload)


@router.patch("/adaptive/gaps/{gap_id}", response_model=KnowledgeGapOut)
def update_gap(
    gap_id: str, payload: KnowledgeGapUpdate, db: Session = Depends(get_db)
) -> KnowledgeGapOut:
    return adaptive_service.update_knowledge_gap(db, gap_id, payload)


@router.delete("/adaptive/gaps/{gap_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_gap(gap_id: str, db: Session = Depends(get_db)) -> None:
    adaptive_service.delete_knowledge_gap(db, gap_id)


@router.post("/adaptive/signals", response_model=SignalActionResult)
def record_signal(payload: SignalCreate, db: Session = Depends(get_db)) -> SignalActionResult:
    return adaptive_service.record_learning_signal(
        db,
        signal_type=payload.signal_type,
        subject_id=payload.subject_id,
        topic_id=payload.topic_id,
        conversation_id=payload.conversation_id,
        message_id=payload.message_id,
        concept=payload.concept,
        value=payload.value,
        commit=True,
    )


@router.post("/adaptive/reset", response_model=AdaptiveResetResult)
def reset_learned_data(
    payload: AdaptiveResetRequest,
    db: Session = Depends(get_db),
) -> AdaptiveResetResult:
    return adaptive_service.reset_learned_data(
        db, include_manual_gaps=payload.include_manual_gaps
    )


# ---- Usage & Tokens History ----

@router.get("/stats/usage", response_model=UsageStatsOut)
def get_usage_stats(
    days: int = Query(30, ge=0, le=3650),
    db: Session = Depends(get_db),
) -> UsageStatsOut:
    return usage_stats_service.get_usage_stats(db, days=days)


@router.post("/stats/reset")
def reset_stats(db: Session = Depends(get_db)) -> dict[str, int]:
    return usage_stats_service.reset_usage_stats(db)
