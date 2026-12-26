from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ORMBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SemesterCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    academic_year: str | None = Field(None, max_length=40)
    is_current: bool = False
    sort_order: int = 0


class SemesterUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    academic_year: str | None = Field(None, max_length=40)
    is_current: bool | None = None
    sort_order: int | None = None


class SemesterOut(ORMBase):
    id: str
    name: str
    academic_year: str | None
    is_current: bool
    sort_order: int
    subject_count: int = 0
    created_at: datetime
    updated_at: datetime


SubjectColorToken = Literal["cobalt", "teal", "slate", "emerald", "amber", "rose", "indigo"]
TopicStatus = Literal["not_started", "in_progress", "completed", "needs_revision"]


class SubjectCreate(BaseModel):
    semester_id: str | None = None
    name: str = Field(..., min_length=1, max_length=200)
    code: str | None = Field(None, max_length=50)
    description: str | None = None
    color_token: SubjectColorToken = "cobalt"
    credits: float | None = Field(None, ge=0, le=50)
    max_marks: float | None = Field(None, ge=0, le=2000)
    internal_marks_max: float | None = Field(None, ge=0, le=2000)
    external_marks_max: float | None = Field(None, ge=0, le=2000)
    exam_date: str | None = Field(None, max_length=32)
    exam_info: str | None = None
    target_marks: float | None = Field(None, ge=0, le=2000)


class SubjectUpdate(BaseModel):
    semester_id: str | None = None
    name: str | None = Field(None, min_length=1, max_length=200)
    code: str | None = Field(None, max_length=50)
    description: str | None = None
    color_token: SubjectColorToken | None = None
    credits: float | None = Field(None, ge=0, le=50)
    max_marks: float | None = Field(None, ge=0, le=2000)
    internal_marks_max: float | None = Field(None, ge=0, le=2000)
    external_marks_max: float | None = Field(None, ge=0, le=2000)
    exam_date: str | None = Field(None, max_length=32)
    exam_info: str | None = None
    target_marks: float | None = Field(None, ge=0, le=2000)


class TopicCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=250)
    description: str | None = None
    parent_topic_id: str | None = None
    status: TopicStatus = "not_started"
    sort_order: int = 0


class TopicUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=250)
    description: str | None = None
    unit_id: str | None = None
    parent_topic_id: str | None = None
    status: TopicStatus | None = None
    sort_order: int | None = None


class TopicOut(ORMBase):
    id: str
    subject_id: str
    unit_id: str
    parent_topic_id: str | None
    title: str
    description: str | None
    status: TopicStatus
    sort_order: int
    document_count: int = 0
    last_studied_at: datetime | None
    created_at: datetime
    updated_at: datetime


class UnitCreate(BaseModel):
    unit_number: int = Field(1, ge=1, le=99)
    title: str = Field(..., min_length=1, max_length=250)
    description: str | None = None
    weightage: float | None = Field(None, ge=0, le=100)
    sort_order: int | None = None


class UnitUpdate(BaseModel):
    unit_number: int | None = Field(None, ge=1, le=99)
    title: str | None = Field(None, min_length=1, max_length=250)
    description: str | None = None
    weightage: float | None = Field(None, ge=0, le=100)
    sort_order: int | None = None


class UnitOut(ORMBase):
    id: str
    subject_id: str
    unit_number: int
    title: str
    description: str | None
    weightage: float | None
    sort_order: int
    topics: list[TopicOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SubjectOut(ORMBase):
    id: str
    semester_id: str | None
    semester_name: str | None = None
    name: str
    code: str | None
    description: str | None
    color_token: str
    credits: float | None
    max_marks: float | None
    internal_marks_max: float | None
    external_marks_max: float | None
    exam_date: str | None
    exam_info: str | None
    target_marks: float | None
    unit_count: int = 0
    topic_count: int = 0
    completed_topic_count: int = 0
    document_count: int = 0
    indexed_document_count: int = 0
    last_accessed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SubjectDetailOut(SubjectOut):
    units: list[UnitOut] = Field(default_factory=list)


class SyllabusUnitDraft(BaseModel):
    unit_number: int = Field(1, ge=1, le=99)
    title: str = Field(..., min_length=1, max_length=250)
    description: str | None = None
    weightage: float | None = Field(None, ge=0, le=100)
    topics: list[str] = Field(default_factory=list)


class SyllabusDraftOut(BaseModel):
    subject_id: str | None = None
    subject_name: str
    code: str | None = None
    semester_id: str | None = None
    credits: float | None = None
    max_marks: float | None = None
    internal_marks_max: float | None = None
    external_marks_max: float | None = None
    exam_info: str | None = None
    description: str | None = None
    document_id: str | None = None
    document_name: str | None = None
    document_status: str | None = None
    parser_used: str = "local_regex"
    warnings: list[str] = Field(default_factory=list)
    units: list[SyllabusUnitDraft] = Field(default_factory=list)


class SyllabusCommitRequest(BaseModel):
    subject_id: str | None = None
    subject_name: str = Field(..., min_length=1, max_length=200)
    code: str | None = Field(None, max_length=50)
    semester_id: str | None = None
    credits: float | None = Field(None, ge=0, le=50)
    max_marks: float | None = Field(None, ge=0, le=2000)
    internal_marks_max: float | None = Field(None, ge=0, le=2000)
    external_marks_max: float | None = Field(None, ge=0, le=2000)
    exam_info: str | None = None
    description: str | None = None
    document_id: str | None = None
    units: list[SyllabusUnitDraft] = Field(default_factory=list)


class SyllabusCommitResult(BaseModel):
    subject_id: str
    subject_name: str
    created_subject: bool
    units_added: int
    topics_added: int
    document_id: str | None = None
