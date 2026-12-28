from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AppContext, get_ctx
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.document_processing.validators import resolve_safe_child, safe_media_type
from app.models.document import DocumentAsset, DocumentPage
from app.schemas.document import (
    DocumentAssetOut,
    DocumentChunkOut,
    DocumentListResponse,
    DocumentOut,
    DocumentPageOut,
    DocumentUpdate,
    DocumentUploadResponse,
    ProcessingJobOut,
)
from app.services import document_service

router = APIRouter(tags=["documents"])


@router.get("/documents", response_model=DocumentListResponse)
def list_documents(
    search: str | None = Query(None),
    subject_id: str | None = Query(None),
    unit_id: str | None = Query(None),
    topic_id: str | None = Query(None),
    file_ext: str | None = Query(None),
    category: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    sort: str = Query("uploaded_desc"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    return document_service.list_documents(
        db,
        search=search,
        subject_id=subject_id,
        unit_id=unit_id,
        topic_id=topic_id,
        file_ext=file_ext,
        category=category,
        status=status_filter,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@router.post("/documents/upload", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_documents(
    files: list[UploadFile] = File(...),
    subject_id: str | None = Form(None),
    unit_id: str | None = Form(None),
    topic_id: str | None = Form(None),
    category: str = Form("lecture_notes"),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> DocumentUploadResponse:
    return await document_service.upload_documents(
        db,
        files=files,
        settings=ctx.settings,
        worker=ctx.worker,
        subject_id=subject_id or None,
        unit_id=unit_id or None,
        topic_id=topic_id or None,
        category=category or "lecture_notes",
    )


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, db: Session = Depends(get_db)) -> DocumentOut:
    doc = document_service.get_document(db, document_id)
    return document_service.serialize_document(db, doc)


@router.patch("/documents/{document_id}", response_model=DocumentOut)
def update_document(
    document_id: str,
    payload: DocumentUpdate,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> DocumentOut:
    updated = document_service.update_document(db, document_id, payload, vector_store=ctx.vector_store)
    if updated.category == "pyq" and updated.subject_id and updated.status == "completed":
        ctx.worker.schedule_pyq_auto_import(updated.id)
    return updated


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> None:
    document_service.delete_document(
        db, document_id, settings=ctx.settings, vector_store=ctx.vector_store
    )


@router.post("/documents/{document_id}/reprocess", response_model=ProcessingJobOut)
async def reprocess_document(
    document_id: str,
    embed_only: bool = Query(False),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ProcessingJobOut:
    return await document_service.reprocess_document(
        db,
        document_id,
        worker=ctx.worker,
        job_type="embed_only" if embed_only else "reprocess",
    )


@router.get("/documents/{document_id}/pages", response_model=list[DocumentPageOut])
def get_pages(document_id: str, db: Session = Depends(get_db)) -> list[DocumentPageOut]:
    return document_service.get_document_pages(db, document_id)


@router.get("/documents/{document_id}/pages/{page_number}/preview")
def get_page_preview(
    document_id: str,
    page_number: int,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> FileResponse:
    page = (
        db.query(DocumentPage)
        .filter(DocumentPage.document_id == document_id, DocumentPage.page_number == page_number)
        .first()
    )
    if not page or not page.preview_path:
        raise NotFoundError("Page preview", f"{document_id}:{page_number}")
    target = resolve_safe_child(ctx.settings.data_dir, page.preview_path)
    if not target.is_file():
        raise NotFoundError("Page preview file")
    ext = target.suffix.lower()
    media = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")
    return FileResponse(target, media_type=media)


@router.get("/documents/{document_id}/chunks", response_model=list[DocumentChunkOut])
def get_chunks(
    document_id: str,
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[DocumentChunkOut]:
    return document_service.get_document_chunks(db, document_id, limit=limit)


@router.get("/documents/{document_id}/assets", response_model=list[DocumentAssetOut])
def get_assets(document_id: str, db: Session = Depends(get_db)) -> list[DocumentAssetOut]:
    return document_service.get_document_assets(db, document_id)


def _content_disposition(filename: str, *, attachment: bool) -> str:
    """RFC 5987 safe Content-Disposition header handling Unicode, spaces, and quotes."""
    disp = "attachment" if attachment else "inline"
    ascii_fallback = (
        filename.encode("ascii", errors="ignore").decode("ascii").replace('"', "_").strip()
        or "document"
    )
    utf8_encoded = quote(filename, safe="")
    return f"{disp}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_encoded}"


class SaveNoteRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=100_000)
    subject_id: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    category: str = "lecture_notes"


@router.post("/documents/from-note", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def create_document_from_note(
    payload: SaveNoteRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> DocumentOut:
    return await document_service.create_note_document(
        db,
        title=payload.title,
        content=payload.content,
        settings=ctx.settings,
        worker=ctx.worker,
        subject_id=payload.subject_id,
        unit_id=payload.unit_id,
        topic_id=payload.topic_id,
        category=payload.category,
    )


@router.get("/documents/{document_id}/file")
def download_document(
    document_id: str,
    download: bool = Query(False),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> FileResponse:
    doc = document_service.get_document(db, document_id)
    target = resolve_safe_child(ctx.settings.data_dir, doc.stored_path)
    if not target.is_file():
        raise NotFoundError("Document file", doc.original_filename)
    headers = {"Content-Disposition": _content_disposition(doc.original_filename, attachment=download)}
    return FileResponse(target, media_type=safe_media_type(target), headers=headers)


@router.get("/assets/{asset_id}/file")
def get_asset_file(
    asset_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> FileResponse:
    asset = db.query(DocumentAsset).filter(DocumentAsset.id == asset_id).first()
    if not asset:
        raise NotFoundError("Asset", asset_id)
    target = resolve_safe_child(ctx.settings.data_dir, asset.file_path)
    if not target.is_file():
        raise NotFoundError("Asset file")
    return FileResponse(target, media_type=safe_media_type(target))


@router.get("/jobs", response_model=list[ProcessingJobOut])
def list_jobs(
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ProcessingJobOut]:
    return document_service.list_jobs(db, status=status_filter, limit=limit)
