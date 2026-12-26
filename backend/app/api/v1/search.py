from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import AppContext, get_ctx
from app.database.session import get_db
from app.rag.retrievers.hybrid import hybrid_retrieve
from app.schemas.rag import QuickSearchResponse, SearchRequest, SearchResponse
from app.services.dashboard_service import quick_search

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse)
async def search_knowledge(
    payload: SearchRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> SearchResponse:
    results, info = await hybrid_retrieve(
        db,
        vector_store=ctx.vector_store,
        secret_store=ctx.secret_store,
        query=payload.query,
        mode=payload.mode,
        top_k=payload.top_k,
        subject_id=payload.subject_id,
        unit_id=payload.unit_id,
        topic_id=payload.topic_id,
        category=payload.category,
        file_ext=payload.file_ext,
        fastembed_cache_dir=ctx.settings.indexes_dir / "models" / "fastembed",
        min_relevance_score=ctx.settings.rag_min_relevance_score,
    )
    return SearchResponse(query=payload.query, results=results, retrieval_info=info)


@router.get("/search/quick", response_model=QuickSearchResponse)
def quick_search_route(
    q: str = Query("", max_length=200),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> QuickSearchResponse:
    return quick_search(db, q, settings=ctx.settings)
