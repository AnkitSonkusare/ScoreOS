from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import AppContext, get_ctx
from app.database.session import get_db
from app.schemas.academic import (
    SemesterCreate,
    SemesterOut,
    SemesterUpdate,
    SubjectCreate,
    SubjectDetailOut,
    SubjectOut,
    SubjectUpdate,
    SyllabusCommitRequest,
    SyllabusCommitResult,
    SyllabusDraftOut,
    TopicCreate,
    TopicOut,
    TopicUpdate,
    UnitCreate,
    UnitOut,
    UnitUpdate,
)
from app.services import academic_service, syllabus_import_service

router = APIRouter(tags=["academic"])


@router.get("/semesters", response_model=list[SemesterOut])
def list_semesters(db: Session = Depends(get_db)) -> list[SemesterOut]:
    return academic_service.list_semesters(db)


@router.post("/semesters", response_model=SemesterOut, status_code=status.HTTP_201_CREATED)
def create_semester(payload: SemesterCreate, db: Session = Depends(get_db)) -> SemesterOut:
    return academic_service.create_semester(db, payload)


@router.patch("/semesters/{semester_id}", response_model=SemesterOut)
def update_semester(
    semester_id: str, payload: SemesterUpdate, db: Session = Depends(get_db)
) -> SemesterOut:
    return academic_service.update_semester(db, semester_id, payload)


@router.delete("/semesters/{semester_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_semester(semester_id: str, db: Session = Depends(get_db)) -> None:
    academic_service.delete_semester(db, semester_id)


@router.get("/subjects", response_model=list[SubjectOut])
def list_subjects(
    semester_id: str | None = Query(None),
    search: str | None = Query(None),
    db: Session = Depends(get_db),
) -> list[SubjectOut]:
    return academic_service.list_subjects(db, semester_id=semester_id, search=search)


@router.post("/subjects", response_model=SubjectOut, status_code=status.HTTP_201_CREATED)
def create_subject(payload: SubjectCreate, db: Session = Depends(get_db)) -> SubjectOut:
    return academic_service.create_subject(db, payload)


@router.post("/subjects/import-syllabus/parse", response_model=SyllabusDraftOut)
async def parse_syllabus_import(
    file: UploadFile | None = File(None),
    text: str | None = Form(None),
    document_id: str | None = Form(None),
    subject_id: str | None = Form(None),
    semester_id: str | None = Form(None),
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> SyllabusDraftOut:
    return await syllabus_import_service.parse_syllabus_to_draft(
        db,
        file=file,
        pasted_text=text,
        document_id=document_id or None,
        subject_id=subject_id or None,
        semester_id=semester_id or None,
        settings=ctx.settings,
        vector_store=ctx.vector_store,
        secret_store=ctx.secret_store,
    )


@router.post("/subjects/import-syllabus/commit", response_model=SyllabusCommitResult)
def commit_syllabus_import(
    payload: SyllabusCommitRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> SyllabusCommitResult:
    return syllabus_import_service.commit_syllabus_draft(
        db, payload, vector_store=ctx.vector_store
    )


@router.get("/subjects/{subject_id}", response_model=SubjectDetailOut)
def get_subject(subject_id: str, db: Session = Depends(get_db)) -> SubjectDetailOut:
    return academic_service.get_subject_detail(db, subject_id)


@router.patch("/subjects/{subject_id}", response_model=SubjectOut)
def update_subject(
    subject_id: str, payload: SubjectUpdate, db: Session = Depends(get_db)
) -> SubjectOut:
    return academic_service.update_subject(db, subject_id, payload)


@router.post("/subjects/{subject_id}/touch", status_code=status.HTTP_204_NO_CONTENT)
def touch_subject(subject_id: str, db: Session = Depends(get_db)) -> None:
    academic_service.touch_subject(db, subject_id)


@router.delete("/subjects/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subject(
    subject_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> None:
    academic_service.delete_subject(db, subject_id, vector_store=ctx.vector_store)


@router.get("/subjects/{subject_id}/syllabus", response_model=list[UnitOut])
def get_syllabus(subject_id: str, db: Session = Depends(get_db)) -> list[UnitOut]:
    return academic_service.get_syllabus_tree(db, subject_id)


@router.post("/subjects/{subject_id}/units", response_model=UnitOut, status_code=status.HTTP_201_CREATED)
def create_unit(
    subject_id: str, payload: UnitCreate, db: Session = Depends(get_db)
) -> UnitOut:
    return academic_service.create_unit(db, subject_id, payload)


@router.patch("/units/{unit_id}", response_model=UnitOut)
def update_unit(unit_id: str, payload: UnitUpdate, db: Session = Depends(get_db)) -> UnitOut:
    return academic_service.update_unit(db, unit_id, payload)


@router.delete("/units/{unit_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_unit(
    unit_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> None:
    academic_service.delete_unit(db, unit_id, vector_store=ctx.vector_store)


@router.post("/units/{unit_id}/topics", response_model=TopicOut, status_code=status.HTTP_201_CREATED)
def create_topic(
    unit_id: str, payload: TopicCreate, db: Session = Depends(get_db)
) -> TopicOut:
    return academic_service.create_topic(db, unit_id, payload)


@router.patch("/topics/{topic_id}", response_model=TopicOut)
def update_topic(topic_id: str, payload: TopicUpdate, db: Session = Depends(get_db)) -> TopicOut:
    return academic_service.update_topic(db, topic_id, payload)


@router.delete("/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_topic(
    topic_id: str,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> None:
    academic_service.delete_topic(db, topic_id, vector_store=ctx.vector_store)
