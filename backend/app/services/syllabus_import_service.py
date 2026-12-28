"""Dedicated Workspace Syllabus Import service (Upload/Paste → Editable Preview → Organize).

Supports:
- Any syllabus file (`pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`, `jpeg`, `webp`)
  stored once in the Document Library with `category="syllabus"` (SHA-256 deduplicated).
- Fast direct text extraction for text-bearing PDF/Office/TXT/MD files; Vision AI for
  image uploads or scanned PDFs with zero selectable text.
- Structured JSON parsing via configured Chat LLM (+ user-configured fallback provider).
- Deterministic offline regex fallback (`_parse_syllabus_locally`) so importing a syllabus
  still works even without an AI API key configured.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ai.providers.capabilities import check_model_image_capability
from app.ai.providers.openai_compat import complete_chat_text
from app.core.config import Settings
from app.core.exceptions import NotFoundError, ScoreOSError
from app.core.secrets import SecretStore
from app.document_processing.chunking.sanitizer import sanitize_page_text
from app.document_processing.chunking.semantic_chunker import chunk_pages
from app.document_processing.indexing.indexer import (
    embed_document_chunks,
    replace_extracted_content,
    sync_document_metadata_to_index,
)
from app.document_processing.parsers.factory import parse_document
from app.document_processing.validators import IMAGE_EXTENSIONS, read_upload_limited, validate_upload
from app.document_processing.vision_client import transcribe_page_with_vision
from app.models.academic import Semester, Subject, SyllabusTopic, SyllabusUnit
from app.models.chat import AIProviderConfig
from app.models.document import Document, DocumentPage
from app.rag.vector_store import QdrantLocalAdapter
from app.schemas.academic import (
    SyllabusCommitRequest,
    SyllabusCommitResult,
    SyllabusDraftOut,
    SyllabusUnitDraft,
)
from app.services.chat_service import get_active_chat_provider, get_active_image_provider, get_fallback_provider
from app.services.settings_service import log_activity

logger = logging.getLogger(__name__)

_ROMAN_MAP: dict[str, int] = {
    "i": 1,
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
    "vi": 6,
    "vii": 7,
    "viii": 8,
    "ix": 9,
    "x": 10,
    "xi": 11,
    "xii": 12,
}

_UNIT_HEADER_RE = re.compile(
    r"^\s*(?:[#>*\s]*)(?:unit|module|chapter|section)\s*(?:-|\s)*(\d+|[ivx]{1,4})\b\s*[:.\-–—]?\s*(.*)$",
    re.IGNORECASE,
)


def _roman_or_int(raw: str, fallback: int) -> int:
    s = (raw or "").strip().lower()
    if s.isdigit():
        return max(1, min(99, int(s)))
    return _ROMAN_MAP.get(s, fallback)


def _clean_topic_item(raw: str) -> str:
    s = re.sub(r"^\s*(?:[-*•▪◦‣]+|\d+[.)]|[a-zA-Z][.)])\s+", "", raw or "")
    s = re.sub(r"\s+", " ", s).strip(" ,;:-–—\t")
    return s[:240]


def _split_top_level_topics(line: str) -> list[str]:
    """Splits semicolon/comma lists without breaking parenthetical expressions like `(A, B)`."""
    if ";" in line:
        sep = ";"
    elif line.count(",") >= 2:
        sep = ","
    else:
        item = _clean_topic_item(line)
        return [item] if item else []

    out: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in line:
        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth > 0:
            depth -= 1
        if ch == sep and depth == 0:
            part = _clean_topic_item("".join(cur))
            if part:
                out.append(part)
            cur = []
        else:
            cur.append(ch)
    tail = _clean_topic_item("".join(cur))
    if tail:
        out.append(tail)
    return out


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    if not raw:
        return None
    s = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", s, re.IGNORECASE)
    if fence:
        s = fence.group(1).strip()
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(s[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _parse_syllabus_locally(
    raw_text: str,
    *,
    fallback_subject_name: str,
) -> SyllabusDraftOut:
    """Deterministic offline syllabus parser used when no LLM is configured or LLM fails."""
    text = sanitize_page_text(raw_text or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    subject_name = fallback_subject_name.strip() or "Imported Subject"
    code: str | None = None
    credits: float | None = None
    max_marks: float | None = None
    internal_marks: float | None = None
    external_marks: float | None = None
    exam_info_parts: list[str] = []

    units: list[SyllabusUnitDraft] = []
    current_unit: SyllabusUnitDraft | None = None

    for line in lines:
        low = line.lower()
        # Extract lightweight metadata lines when outside unit bodies (or explicit labels)
        if code is None:
            m_code = re.search(r"(?:course|subject)\s*code\s*[:\-]\s*([A-Za-z0-9\-/ ]{2,20})", line, re.IGNORECASE)
            if m_code:
                code = m_code.group(1).strip()
                continue
        if credits is None:
            m_cr = re.search(r"\bcredits?\s*[:\-]\s*(\d+(?:\.\d+)?)", line, re.IGNORECASE)
            if m_cr:
                credits = float(m_cr.group(1))
        if max_marks is None:
            m_mm = re.search(r"(?:max(?:imum)?|total)\s*marks\s*[:\-]\s*(\d+(?:\.\d+)?)", line, re.IGNORECASE)
            if m_mm:
                max_marks = float(m_mm.group(1))
        if internal_marks is None:
            m_im = re.search(r"internal\s*(?:marks|assessment)?\s*[:\-]\s*(\d+(?:\.\d+)?)", line, re.IGNORECASE)
            if m_im:
                internal_marks = float(m_im.group(1))
        if external_marks is None:
            m_em = re.search(r"(?:external|end[\s\-]?sem(?:ester)?)\s*(?:marks|exam)?\s*[:\-]\s*(\d+(?:\.\d+)?)", line, re.IGNORECASE)
            if m_em:
                external_marks = float(m_em.group(1))
        m_subj = re.search(r"^(?:subject|course)(?:\s*name|\s*title)?\s*[:\-]\s*(.+)$", line, re.IGNORECASE)
        if m_subj and current_unit is None:
            cand = m_subj.group(1).strip()
            if 2 <= len(cand) <= 140 and fallback_subject_name in ("", "Imported Subject"):
                subject_name = cand
                continue

        if any(k in low for k in ("hours:", "credits:", "max marks:", "total marks:")) and current_unit is None:
            exam_info_parts.append(line[:180])
            continue

        m_unit = _UNIT_HEADER_RE.match(line)
        if m_unit:
            num = _roman_or_int(m_unit.group(1), len(units) + 1)
            rest = m_unit.group(2).strip(" :-–—")
            weightage: float | None = None
            m_w = re.search(r"\((\d+(?:\.\d+)?)\s*(?:%|marks?|hrs?|hours?)\)", rest, re.IGNORECASE)
            if m_w and "%" in m_w.group(0):
                weightage = min(100.0, float(m_w.group(1)))
            title = rest if rest else f"Unit {num}"
            # If title actually packs inline topics after ':' (e.g. "Unit 1: Basics: Sets, Relations")
            inline_topics: list[str] = []
            if ":" in title:
                left, right = title.split(":", 1)
                if len(left.strip()) >= 3 and len(right.strip()) >= 4:
                    title = left.strip()
                    inline_topics = _split_top_level_topics(right)
            current_unit = SyllabusUnitDraft(
                unit_number=num,
                title=title[:220],
                weightage=weightage,
                topics=inline_topics,
            )
            units.append(current_unit)
            continue

        if current_unit is not None:
            # Stop collecting obvious footer metadata
            if re.match(r"^(?:textbooks?|reference\s*books?|recommended\s*books?|course\s*outcomes?)\s*[:\-]?", low):
                current_unit = None
                continue
            for t in _split_top_level_topics(line):
                if 2 <= len(t) <= 220 and t.lower() not in {x.lower() for x in current_unit.topics}:
                    current_unit.topics.append(t)

    # If no explicit Unit/Module headings were present, create a single editable starter unit
    if not units and lines:
        starter_topics: list[str] = []
        for ln in lines[:40]:
            for t in _split_top_level_topics(ln):
                if 3 <= len(t) <= 200 and t.lower() not in {x.lower() for x in starter_topics}:
                    starter_topics.append(t)
        if starter_topics:
            units.append(
                SyllabusUnitDraft(
                    unit_number=1,
                    title="Core Syllabus Topics",
                    topics=starter_topics[:30],
                )
            )

    return SyllabusDraftOut(
        subject_name=subject_name,
        code=code,
        credits=credits,
        max_marks=max_marks,
        internal_marks_max=internal_marks,
        external_marks_max=external_marks,
        exam_info="; ".join(exam_info_parts)[:500] or None,
        parser_used="local_regex",
        units=units,
    )


def _normalize_llm_draft(
    data: dict[str, Any],
    *,
    fallback_subject_name: str,
    model_label: str,
) -> SyllabusDraftOut:
    raw_units = data.get("units") or []
    units: list[SyllabusUnitDraft] = []
    for idx, u in enumerate(raw_units, start=1):
        if not isinstance(u, dict):
            continue
        title = str(u.get("title") or f"Unit {idx}").strip()[:240]
        try:
            u_num = max(1, min(99, int(u.get("unit_number") or idx)))
        except (TypeError, ValueError):
            u_num = idx
        weight = u.get("weightage")
        try:
            weight_val = max(0.0, min(100.0, float(weight))) if weight not in (None, "") else None
        except (TypeError, ValueError):
            weight_val = None
        seen_t: set[str] = set()
        topics: list[str] = []
        for raw_t in u.get("topics") or []:
            t_str = _clean_topic_item(str(raw_t))
            if t_str and t_str.lower() not in seen_t:
                seen_t.add(t_str.lower())
                topics.append(t_str)
        units.append(
            SyllabusUnitDraft(
                unit_number=u_num,
                title=title,
                description=str(u.get("description")).strip()[:400] if u.get("description") else None,
                weightage=weight_val,
                topics=topics,
            )
        )

    def _opt_float(key: str, hi: float) -> float | None:
        v = data.get(key)
        if v in (None, ""):
            return None
        try:
            f = float(v)
            return f if 0 <= f <= hi else None
        except (TypeError, ValueError):
            return None

    return SyllabusDraftOut(
        subject_name=(str(data.get("subject_name") or "").strip() or fallback_subject_name or "Imported Subject")[:200],
        code=str(data.get("code")).strip()[:50] if data.get("code") else None,
        credits=_opt_float("credits", 50),
        max_marks=_opt_float("max_marks", 2000),
        internal_marks_max=_opt_float("internal_marks_max", 2000),
        external_marks_max=_opt_float("external_marks_max", 2000),
        exam_info=str(data.get("exam_info")).strip()[:600] if data.get("exam_info") else None,
        description=str(data.get("description")).strip()[:600] if data.get("description") else None,
        parser_used=f"ai:{model_label}",
        units=units,
    )


def _build_vision_fn_for_syllabus(
    db: Session, secret_store: SecretStore
) -> tuple[Any | None, str | None]:
    """Builds a Vision AI callback (with fallback) only when needed for image/scanned syllabi."""
    img_prov = get_active_image_provider(db)
    fb_img_prov = get_fallback_provider(db, "image", exclude_id=img_prov.id if img_prov else None)
    cands: list[tuple[AIProviderConfig, str]] = []
    for p in (img_prov, fb_img_prov):
        if p is not None and p.image_model:
            cands.append((p, str(p.image_model)))
    if not cands:
        return None, None

    verified: list[tuple[AIProviderConfig, str, str | None]] = []
    for p, model in cands:
        key = secret_store.decrypt(p.encrypted_api_key)
        cap = check_model_image_capability(
            base_url=p.base_url,
            api_key=key,
            model=model,
            provider_type=p.provider_type,
        )
        if cap.capable is not False:
            verified.append((p, model, key))
    if not verified:
        return None, None

    def _call(img_path: Path):
        last_res = None
        for p, model, key in verified:
            res = transcribe_page_with_vision(
                img_path,
                base_url=p.base_url,
                api_key=key,
                model=model,
                timeout_seconds=max(int(p.timeout_seconds or 180), 180),
                provider_type=p.provider_type,
            )
            last_res = res
            if res.text:
                return res
        return last_res

    return _call, f"{verified[0][0].name} · {verified[0][1]}"


async def _ingest_and_extract_syllabus_file(
    db: Session,
    *,
    upload: UploadFile,
    subject_id: str | None,
    settings: Settings,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
) -> tuple[Document, str, list[str]]:
    raw_name = upload.filename or "syllabus"
    content = await read_upload_limited(upload, settings.max_upload_bytes)
    safe_name, ext, mime_type, digest = validate_upload(
        raw_name,
        content,
        settings.max_upload_bytes,
        declared_mime=upload.content_type,
    )
    warnings: list[str] = []

    existing = db.query(Document).filter(Document.sha256_hash == digest).first()
    if existing is not None:
        if existing.category != "syllabus":
            existing.category = "syllabus"
            db.commit()
        pages_text = [
            p.text_content or ""
            for p in db.query(DocumentPage)
            .filter(DocumentPage.document_id == existing.id)
            .order_by(DocumentPage.page_number)
            .all()
        ]
        joined = sanitize_page_text("\n\n".join(pages_text))
        if joined:
            warnings.append(f"Reused already uploaded file '{existing.original_filename}'.")
            return existing, joined, warnings
        doc = existing
        dest = settings.data_dir / existing.stored_path
    else:
        doc = Document(
            subject_id=subject_id,
            original_filename=safe_name,
            stored_path="",
            mime_type=mime_type,
            file_ext=ext,
            file_size=len(content),
            sha256_hash=digest,
            category="syllabus",
            status="processing",
            progress=25,
            embedding_status="pending",
        )
        db.add(doc)
        db.flush()
        folder = settings.uploads_dir / doc.id
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / safe_name
        dest.write_bytes(content)
        doc.stored_path = dest.relative_to(settings.data_dir).as_posix()
        db.commit()
        db.refresh(doc)

    t0 = time.monotonic()
    vision_fn = None
    vision_label = None
    # Fast path: extract embedded text directly for PDF/Office/TXT/MD; only invoke Vision for images or scanned PDFs
    if ext in IMAGE_EXTENSIONS:
        vision_fn, vision_label = await asyncio.to_thread(_build_vision_fn_for_syllabus, db, secret_store)
        if vision_fn is None:
            raise ScoreOSError(
                "No vision-capable model configured to read an image syllabus. Configure an Image / Vision model in Settings or upload a PDF/DOCX/TXT syllabus or paste text.",
                code="vision_required",
                status_code=400,
            )

    parsed = await asyncio.to_thread(
        parse_document,
        file_path=dest,
        file_ext=ext,
        document_id=doc.id,
        data_dir=settings.data_dir,
        assets_dir=settings.extracted_assets_dir,
        vision_fn=vision_fn,
        vision_max_workers=2,
    )
    raw_text = sanitize_page_text("\n\n".join(p.text_content or "" for p in parsed.pages))

    # Scanned PDF fallback: zero selectable text -> retry via Vision AI if configured
    if not raw_text and ext == "pdf" and vision_fn is None:
        vision_fn, vision_label = await asyncio.to_thread(_build_vision_fn_for_syllabus, db, secret_store)
        if vision_fn is not None:
            warnings.append(f"Scanned PDF detected — read pages via {vision_label}.")
            parsed = await asyncio.to_thread(
                parse_document,
                file_path=dest,
                file_ext=ext,
                document_id=doc.id,
                data_dir=settings.data_dir,
                assets_dir=settings.extracted_assets_dir,
                vision_fn=vision_fn,
                vision_max_workers=2,
            )
            raw_text = sanitize_page_text("\n\n".join(p.text_content or "" for p in parsed.pages))

    chunks = await asyncio.to_thread(
        chunk_pages,
        parsed.pages,
        target_chars=settings.chunk_target_chars,
        overlap_chars=settings.chunk_overlap_chars,
        min_chars=settings.chunk_min_chars,
    )
    replace_extracted_content(db, doc, parsed, chunks, vector_store=vector_store)
    doc.status = "completed"
    doc.progress = 100
    doc.error_message = None if raw_text else "No readable text found in syllabus file."
    doc.processing_ms = int((time.monotonic() - t0) * 1000)
    db.commit()

    # Best-effort embeddings (keeps syllabus immediately searchable via FTS5 even offline)
    if chunks:
        try:
            await embed_document_chunks(
                db,
                doc,
                vector_store=vector_store,
                secret_store=secret_store,
                fastembed_cache_dir=settings.indexes_dir / "models" / "fastembed",
            )
        except Exception as emb_exc:
            logger.debug("Syllabus embedding skipped (%s); FTS5 remains active.", emb_exc)

    warnings.extend(parsed.warnings)
    return doc, raw_text, warnings


async def parse_syllabus_to_draft(
    db: Session,
    *,
    file: UploadFile | None,
    pasted_text: str | None,
    document_id: str | None,
    subject_id: str | None,
    semester_id: str | None,
    settings: Settings,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
) -> SyllabusDraftOut:
    warnings: list[str] = []
    doc: Document | None = None
    source_text = (pasted_text or "").strip()

    existing_subject: Subject | None = None
    if subject_id:
        existing_subject = db.query(Subject).filter(Subject.id == subject_id).first()
        if not existing_subject:
            raise NotFoundError("Subject", subject_id)

    if file is not None and (file.filename or "").strip():
        doc, file_text, file_warnings = await _ingest_and_extract_syllabus_file(
            db,
            upload=file,
            subject_id=subject_id,
            settings=settings,
            vector_store=vector_store,
            secret_store=secret_store,
        )
        warnings.extend(file_warnings)
        source_text = f"{file_text}\n\n{source_text}".strip() if source_text else file_text
    elif document_id:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            raise NotFoundError("Document", document_id)
        doc_pages = (
            db.query(DocumentPage)
            .filter(DocumentPage.document_id == doc.id)
            .order_by(DocumentPage.page_number)
            .all()
        )
        doc_text = sanitize_page_text("\n\n".join(p.text_content or "" for p in doc_pages))
        source_text = f"{doc_text}\n\n{source_text}".strip() if source_text else doc_text

    if not source_text:
        raise ScoreOSError(
            "Provide a readable syllabus file (PDF/DOCX/PPTX/TXT/MD/image) or paste syllabus text to parse.",
            code="empty_syllabus",
            status_code=400,
        )

    fallback_name = (
        existing_subject.name
        if existing_subject
        else (Path(doc.original_filename).stem.replace("_", " ").replace("-", " ").strip() if doc else "Imported Subject")
    )

    draft: SyllabusDraftOut | None = None
    chat_p = get_active_chat_provider(db)
    fb_chat_p = get_fallback_provider(db, "chat", exclude_id=chat_p.id if chat_p else None)
    llm_candidates = [p for p in (chat_p, fb_chat_p) if p is not None and p.chat_model]

    system_prompt = (
        "You extract structured academic syllabus JSON from raw syllabus text. "
        "Return ONLY a single valid JSON object (no commentary) matching this exact schema:\n"
        "{\n"
        '  "subject_name": "string",\n'
        '  "code": "string or null",\n'
        '  "credits": number_or_null,\n'
        '  "max_marks": number_or_null,\n'
        '  "internal_marks_max": number_or_null,\n'
        '  "external_marks_max": number_or_null,\n'
        '  "exam_info": "string or null",\n'
        '  "description": "short 1-2 sentence overview or null",\n'
        '  "units": [\n'
        '    {"unit_number": 1, "title": "string", "description": "string or null", "weightage": number_or_null, "topics": ["string", ...]}\n'
        "  ]\n"
        "}\n"
        "Rules: preserve all syllabus units/modules in order; keep topic names crisp and exam-oriented; "
        "exclude textbooks/reference lists/grading boilerplate from topics; never invent facts missing from the text."
    )

    for prov in llm_candidates:
        try:
            key = secret_store.decrypt(prov.encrypted_api_key)
            raw_reply = await complete_chat_text(
                base_url=prov.base_url,
                api_key=key,
                provider_type=prov.provider_type,
                model=str(prov.chat_model),
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Syllabus text:\n\n{source_text[:28000]}"},
                ],
                temperature=0.1,
                max_tokens=3600,
                timeout_seconds=min(max(int(prov.timeout_seconds or 90), 45), 120),
            )
            parsed_json = _extract_json_object(raw_reply)
            if parsed_json and isinstance(parsed_json.get("units"), list):
                draft = _normalize_llm_draft(
                    parsed_json,
                    fallback_subject_name=fallback_name,
                    model_label=f"{prov.name} · {prov.chat_model}",
                )
                break
        except Exception as exc:
            logger.warning("Syllabus LLM parse failed on %s: %s", prov.name, exc)
            warnings.append(f"AI parser ({prov.name}) unavailable — trying fallback.")

    if draft is None:
        draft = _parse_syllabus_locally(source_text, fallback_subject_name=fallback_name)
        if llm_candidates:
            warnings.append("Used built-in offline syllabus parser. Please review and adjust units/topics below.")
        else:
            warnings.append("No AI chat model configured — used built-in offline syllabus parser. Review and edit before saving.")

    draft.subject_id = existing_subject.id if existing_subject else None
    if existing_subject:
        draft.subject_name = existing_subject.name
        draft.code = draft.code or existing_subject.code
        draft.semester_id = existing_subject.semester_id
        draft.credits = draft.credits if draft.credits is not None else existing_subject.credits
        draft.max_marks = draft.max_marks if draft.max_marks is not None else existing_subject.max_marks
        draft.internal_marks_max = (
            draft.internal_marks_max
            if draft.internal_marks_max is not None
            else existing_subject.internal_marks_max
        )
        draft.external_marks_max = (
            draft.external_marks_max
            if draft.external_marks_max is not None
            else existing_subject.external_marks_max
        )
        draft.exam_info = draft.exam_info or existing_subject.exam_info
        draft.description = draft.description or existing_subject.description
    else:
        draft.semester_id = semester_id or None

    if doc is not None:
        draft.document_id = doc.id
        draft.document_name = doc.original_filename
        draft.document_status = doc.status

    draft.warnings = list(dict.fromkeys([*warnings, *draft.warnings]))
    return draft


def commit_syllabus_draft(
    db: Session,
    payload: SyllabusCommitRequest,
    *,
    vector_store: QdrantLocalAdapter,
) -> SyllabusCommitResult:
    created_subject = False
    subj: Subject | None = None

    if payload.subject_id:
        subj = db.query(Subject).filter(Subject.id == payload.subject_id).first()
        if not subj:
            raise NotFoundError("Subject", payload.subject_id)
    else:
        q = db.query(Subject).filter(func.lower(Subject.name) == payload.subject_name.strip().lower())
        if payload.semester_id:
            q = q.filter(Subject.semester_id == payload.semester_id)
        subj = q.first()

    if payload.semester_id:
        sem_exists = db.query(Semester.id).filter(Semester.id == payload.semester_id).first()
        if not sem_exists:
            raise NotFoundError("Semester", payload.semester_id)

    if subj is None:
        subj = Subject(
            name=payload.subject_name.strip(),
            code=payload.code.strip() if payload.code else None,
            semester_id=payload.semester_id or None,
            description=payload.description.strip() if payload.description else None,
            credits=payload.credits,
            max_marks=payload.max_marks,
            internal_marks_max=payload.internal_marks_max,
            external_marks_max=payload.external_marks_max,
            exam_info=payload.exam_info.strip() if payload.exam_info else None,
            color_token="cobalt",
        )
        db.add(subj)
        db.flush()
        created_subject = True
    else:
        # Fill blank fields or apply edited metadata cleanly
        if payload.code and not subj.code:
            subj.code = payload.code.strip()
        if payload.description and not subj.description:
            subj.description = payload.description.strip()
        if payload.credits is not None and subj.credits is None:
            subj.credits = payload.credits
        if payload.max_marks is not None and subj.max_marks is None:
            subj.max_marks = payload.max_marks
        if payload.internal_marks_max is not None and subj.internal_marks_max is None:
            subj.internal_marks_max = payload.internal_marks_max
        if payload.external_marks_max is not None and subj.external_marks_max is None:
            subj.external_marks_max = payload.external_marks_max
        if payload.exam_info and not subj.exam_info:
            subj.exam_info = payload.exam_info.strip()

    existing_units = {
        u.unit_number: u
        for u in db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == subj.id).all()
    }
    units_added = 0
    topics_added = 0

    for u_idx, u_draft in enumerate(payload.units, start=1):
        clean_title = (u_draft.title or f"Unit {u_draft.unit_number or u_idx}").strip()[:240]
        if not clean_title:
            continue
        unit_num = max(1, min(99, int(u_draft.unit_number or u_idx)))
        unit = existing_units.get(unit_num)
        if unit is None:
            unit = SyllabusUnit(
                subject_id=subj.id,
                unit_number=unit_num,
                title=clean_title,
                description=u_draft.description.strip() if u_draft.description else None,
                weightage=u_draft.weightage,
                sort_order=unit_num,
            )
            db.add(unit)
            db.flush()
            existing_units[unit_num] = unit
            units_added += 1
        else:
            if u_draft.weightage is not None and unit.weightage is None:
                unit.weightage = u_draft.weightage
            if u_draft.description and not unit.description:
                unit.description = u_draft.description.strip()

        existing_topics = {
            t.title.strip().lower()
            for t in db.query(SyllabusTopic).filter(SyllabusTopic.unit_id == unit.id).all()
        }
        next_order = len(existing_topics) + 1
        for raw_topic in u_draft.topics:
            topic_title = _clean_topic_item(raw_topic)
            if not topic_title:
                continue
            low = topic_title.lower()
            if low in existing_topics:
                continue
            db.add(
                SyllabusTopic(
                    subject_id=subj.id,
                    unit_id=unit.id,
                    title=topic_title,
                    status="not_started",
                    sort_order=next_order,
                )
            )
            existing_topics.add(low)
            next_order += 1
            topics_added += 1

    linked_doc_id: str | None = None
    if payload.document_id:
        doc = db.query(Document).filter(Document.id == payload.document_id).first()
        if doc is not None:
            doc.subject_id = subj.id
            doc.category = "syllabus"
            db.flush()
            linked_doc_id = doc.id
            db.commit()
            sync_document_metadata_to_index(db, doc, vector_store)
        else:
            db.commit()
    else:
        db.commit()

    log_activity(
        db,
        event_type="syllabus_imported",
        entity_type="subject",
        entity_id=subj.id,
        subject_id=subj.id,
        title=f"Imported syllabus for {subj.name}",
        detail=f"{units_added} unit(s) · {topics_added} topic(s)",
    )
    db.commit()

    return SyllabusCommitResult(
        subject_id=subj.id,
        subject_name=subj.name,
        created_subject=created_subject,
        units_added=units_added,
        topics_added=topics_added,
        document_id=linked_doc_id,
    )
