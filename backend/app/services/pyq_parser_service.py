"""Hybrid PYQ Question Paper Import & Auto-Import service.

1. Reuses already-parsed Library Markdown (0× double Vision cost) when importing from Library.
2. Supports fresh file upload (saved under category='pyq'), Ctrl+V image paste, or raw text.
3. Supports **Markdown table papers** (e.g. | Q.1 | ... | 5 | CO-1 |) AND classic numbered papers
   while keeping dependent sub-parts intact under their single shared mark.
4. Automatically refines Library→PYQ imports via the active Chat LLM (when configured),
   falling back gracefully to the deterministic local parser.
5. Always runs ``auto_repair_pyq_draft`` + ``audit_pyq_draft`` to catch mark duplication,
   orphaned sub-parts, garbled Markdown, and duplicate titles.
6. Broadcasts real-time ``pyq.updated`` progress events for the Backend Activity Flowchart popup.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from typing import Any

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.ai.providers.capabilities import check_model_image_capability
from app.ai.providers.openai_compat import complete_chat_text
from app.core.config import Settings
from app.core.events import event_hub
from app.core.exceptions import NotFoundError, ScoreOSError
from app.core.secrets import SecretStore
from app.database.fts import extract_query_terms
from app.document_processing.chunking.sanitizer import sanitize_page_text
from app.document_processing.parsers.factory import parse_document
from app.document_processing.validators import IMAGE_EXTENSIONS, read_upload_limited, validate_upload
from app.document_processing.vision_client import transcribe_page_with_vision
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.document import Document, DocumentPage
from app.models.pyq import PyqPaper, PyqQuestion
from app.rag.vector_store import QdrantLocalAdapter
from app.schemas.pyq import (
    PyqCommitRequest,
    PyqDraftOut,
    PyqQuestionDraft,
)
from app.services.chat_service import (
    get_active_chat_provider,
    get_active_image_provider,
    get_fallback_provider,
)
from app.services.pyq_clustering_service import embed_pyq_questions, recompute_subject_clusters
from app.services.pyq_validator import (
    _CO_MARK_RE,
    audit_pyq_draft,
    auto_repair_pyq_draft,
    build_clean_paper_title,
    clean_question_text,
    infer_exam_name,
    infer_exam_year,
    pick_best_syllabus_topic,
)
from app.services.settings_service import log_activity
from app.services.usage_stats_service import estimate_tokens, record_usage_event

logger = logging.getLogger(__name__)

_SUBJECT_PYQ_LOCKS: dict[str, asyncio.Lock] = {}


def _get_subject_lock(subject_id: str) -> asyncio.Lock:
    lock = _SUBJECT_PYQ_LOCKS.get(subject_id)
    if lock is None:
        lock = asyncio.Lock()
        _SUBJECT_PYQ_LOCKS[subject_id] = lock
    return lock

_TOTAL_MARKS_RE = re.compile(
    r"(?:max(?:imum)?\.?\s*marks|total\s*marks|m\.?m\.?)\s*\*?\*?\s*[:=\-]?\s*\*?\*?\s*(\d{2,3})",
    re.IGNORECASE,
)
_SECTION_RE = re.compile(r"^\s*(?:#+\s*|\*\*)?(section|part)\s*[:\-–]?\s*([A-E1-5])\b", re.IGNORECASE)
_Q_START_RE = re.compile(
    r"^\s*(?:#+\s*|\*\*)?(?:Q(?:uestion)?\.?\s*)?(\d{1,2})\s*[.):\-–]\*?\*?\s+(.+)$",
    re.IGNORECASE,
)
_SUB_TOP_RE = re.compile(r"^\s*\(([a-h])\)\s+(.+)$", re.IGNORECASE)
_MARKS_END_RE = re.compile(r"[\[(]\s*(\d+(?:\.\d+)?)\s*(?:marks?|m|pts?|points?)?\s*[\])]\s*$", re.IGNORECASE)
_CO_MARKS_END_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*\(\s*(?:\\text\{\s*)?CO\s*[-–]?\s*\d+(?:\s*[,&/]\s*\d+)*(?:\s*/\s*L\s*\d+)?\s*\}?\s*\)\s*$",
    re.IGNORECASE,
)
_MARKS_INLINE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*marks?\b", re.IGNORECASE)
_PAGE_MARKER_RE = re.compile(r"^<!--\s*page:(\d+)\s*-->$")
_PAGE_SPLIT_RE = re.compile(r"(?=<!--\s*page:\d+\s*-->)")
_TABLE_ROW_RE = re.compile(r"^\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.*?)\s*(?:\|.*)?$")


def _escape_invalid_json_backslashes(raw: str) -> str:
    """Escapes unescaped LaTeX backslashes inside JSON string literals without corrupting valid JSON escapes."""
    out: list[str] = []
    in_str = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if not in_str:
            out.append(ch)
            if ch == '"':
                in_str = True
            i += 1
            continue

        if ch == '"':
            out.append(ch)
            in_str = False
            i += 1
            continue

        if ch == "\\":
            if i + 1 >= n:
                out.append("\\\\")
                i += 1
                continue
            nxt = raw[i + 1]
            # Already escaped backslash or quote or slash
            if nxt in ('"', "\\", "/"):
                out.append("\\" + nxt)
                i += 2
                continue
            # Valid unicode escape \uXXXX
            if nxt == "u" and i + 5 < n and all(c in "0123456789abcdefABCDEF" for c in raw[i + 2 : i + 6]):
                out.append(raw[i : i + 6])
                i += 6
                continue
            # Single-char JSON escapes (\n, \t, \r, \b, \f): escape when followed by another letter (e.g. \frac, \text, \begin)
            if nxt in ("b", "f", "n", "r", "t"):
                after = raw[i + 2] if i + 2 < n else ""
                if after.isalpha():
                    out.append("\\\\" + nxt)
                else:
                    out.append("\\" + nxt)
                i += 2
                continue
            # Any other backslash (e.g. \psi, \sqrt, \langle, \omega, \cdot, \,) -> escape it!
            out.append("\\\\" + nxt)
            i += 2
            continue

        out.append(ch)
        i += 1
    return "".join(out)


def _parse_ai_json_response(raw_resp: str) -> dict[str, Any]:
    """Strips code fences, escapes invalid LaTeX backslashes, and parses strict JSON dict."""
    cleaned = (raw_resp or "").strip()
    fence_m = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if fence_m:
        cleaned = fence_m.group(1).strip()
    m_json = re.search(r"\{[\s\S]*\}", cleaned)
    if not m_json:
        raise ScoreOSError("Could not parse structured JSON from AI response.", code="pyq_parse_error")
    candidate = m_json.group(0)
    try:
        obj = json.loads(candidate)
    except json.JSONDecodeError:
        try:
            obj = json.loads(_escape_invalid_json_backslashes(candidate))
        except Exception as exc:
            raise ScoreOSError(
                f"Could not parse structured JSON from AI response: {exc}",
                code="pyq_parse_error",
            ) from exc
    if not isinstance(obj, dict):
        raise ScoreOSError("AI response JSON was not an object.", code="pyq_parse_error")
    return obj


def _chunk_paper_by_pages(raw_text: str, max_chars: int = 6000) -> list[str]:
    """Splits paper text along ``<!-- page:N -->`` markers so multi-page papers don't truncate."""
    text = (raw_text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    segments = [s.strip() for s in _PAGE_SPLIT_RE.split(text) if s.strip()]
    if len(segments) <= 1:
        # Fallback for markerless long text: split along paragraph boundaries
        segments = [s.strip() for s in re.split(r"\n{2,}", text) if s.strip()]

    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for seg in segments:
        if len(seg) > max_chars:
            if cur:
                chunks.append("\n\n".join(cur))
                cur, cur_len = [], 0
            # Split oversized single page cleanly on line boundaries
            sub_lines: list[str] = []
            sub_len = 0
            for ln in seg.splitlines():
                if sub_lines and sub_len + len(ln) + 1 > max_chars:
                    chunks.append("\n".join(sub_lines))
                    sub_lines, sub_len = [], 0
                sub_lines.append(ln)
                sub_len += len(ln) + 1
            if sub_lines:
                chunks.append("\n".join(sub_lines))
            continue

        add_len = len(seg) + (2 if cur else 0)
        if cur and cur_len + add_len > max_chars:
            chunks.append("\n\n".join(cur))
            cur = [seg]
            cur_len = len(seg)
        else:
            cur.append(seg)
            cur_len += add_len
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks


async def _emit_pyq_progress(
    job_id: str | None,
    *,
    title: str,
    stage_key: str,
    message: str,
    progress: int,
    filename: str | None = None,
    done: bool = False,
    error: str | None = None,
    duration_ms: int | None = None,
    tech_meta: dict[str, Any] | None = None,
    document_id: str | None = None,
    paper_id: str | None = None,
) -> None:
    if not job_id and not done:
        return
    await event_hub.broadcast(
        "pyq.updated",
        {
            "job_id": job_id or f"pyq-{uuid.uuid4().hex[:8]}",
            "title": title,
            "filename": filename,
            "stage_key": stage_key,
            "stage_message": message,
            "progress": progress,
            "done": done,
            "error": error,
            "duration_ms": duration_ms,
            "tech_meta": tech_meta or {},
            "document_id": document_id,
            "paper_id": paper_id,
        },
    )


def _infer_question_type(text: str) -> str:
    low = text.lower()
    if re.search(r"\([a-d]\).*\([b-d]\)", low) and any(k in low for k in ("choose", "which of the following", "tick")):
        return "mcq"
    if any(k in low for k in ("derive", "derivation", "obtain an expression", "show that", "prove that", "expression for")):
        return "derivation"
    if any(k in low for k in ("calculate", "find the", "determine the", "evaluate", "compute", "given that", "numerical")):
        return "numerical"
    if any(k in low for k in ("compare", "distinguish", "differentiate between", "difference between", "versus", " vs ")):
        return "comparison"
    if any(k in low for k in ("draw", "sketch", "diagram", "block diagram", "neat label", "well-labeled", "illustrate with diagram")):
        return "diagram"
    if any(k in low for k in ("define ", "what is ", "what are ", "state ", "short note on")):
        return "definition"
    if any(
        k in low
        for k in (
            "write a program",
            "write code",
            "write a function",
            "write a script",
            "write a query",
            "pseudocode",
            "implement an algorithm",
            "algorithm to ",
            "time complexity",
            "space complexity",
            "```",
        )
    ):
        return "programming"
    if any(k in low for k in ("case study", "scenario", "read the following")):
        return "case_based"
    if len(text) > 260 or any(k in low for k in ("explain in detail", "discuss in detail", "elaborate")):
        return "long_answer"
    return "short_answer"


def _infer_cognitive_level(q_type: str, text: str) -> str:
    low = text.lower()
    if q_type in ("definition", "mcq") or any(k in low for k in ("define", "state", "list", "name")):
        return "remember"
    if q_type in ("numerical", "programming", "derivation") or any(k in low for k in ("calculate", "solve", "apply", "derive", "obtain")):
        return "apply"
    if q_type in ("comparison", "case_based") or any(k in low for k in ("compare", "analyze", "why")):
        return "analyze"
    return "understand"


def _infer_difficulty(marks: float | None, q_type: str) -> str:
    if marks is not None:
        if marks >= 8:
            return "hard"
        if marks <= 3:
            return "easy"
    if q_type in ("derivation", "case_based"):
        return "hard"
    if q_type in ("definition", "mcq"):
        return "easy"
    return "medium"


def _extract_marks(text: str) -> tuple[str, float | None]:
    cleaned = text.strip()
    mc = _CO_MARKS_END_RE.search(cleaned)
    if mc:
        val = float(mc.group(1))
        if 0.5 <= val <= 100:
            return cleaned[: mc.start()].strip(), val
    m = _MARKS_END_RE.search(cleaned)
    if m:
        val = float(m.group(1))
        if 0.5 <= val <= 100:
            return cleaned[: m.start()].strip(), val
    m2 = _MARKS_INLINE_RE.search(cleaned)
    if m2:
        val = float(m2.group(1))
        if 0.5 <= val <= 100:
            return cleaned, val
    return cleaned, None


def _auto_map_syllabus(
    text: str,
    units: list[SyllabusUnit],
    topics: list[SyllabusTopic],
) -> tuple[str | None, str | None]:
    return pick_best_syllabus_topic(text, units, topics)


def _try_parse_table_rows(
    lines: list[str],
    units: list[SyllabusUnit],
    topics: list[SyllabusTopic],
) -> list[PyqQuestionDraft]:
    """Extracts complete question rows from tabular papers, auto-detecting the question-text column."""
    drafts: list[PyqQuestionDraft] = []
    cur_page = 1
    for line in lines:
        pm = _PAGE_MARKER_RE.match(line)
        if pm:
            cur_page = int(pm.group(1))
            continue
        if not line.startswith("|"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 3:
            continue
        qcell = re.sub(r"[*_`]", "", cols[0]).strip()
        qm = re.match(r"^Q\.?\s*(\d{1,2})\s*([a-h])?$", qcell, re.IGNORECASE)
        if not qm:
            continue
        # Auto-detect question-text column as the longest non-numeric column after Q.No
        candidates: list[tuple[int, int, str]] = []
        for c_idx in range(1, len(cols)):
            raw_c = re.sub(r"[*_`]", "", cols[c_idx]).strip()
            if not raw_c or re.fullmatch(r"\d+(?:\.\d+)?", raw_c):
                continue
            if re.fullmatch(r"(?:CO|LO|PO|L)\s*[-–]?\s*\d+(?:[,&/]\s*[A-Za-z0-9]+)*", raw_c, re.IGNORECASE):
                continue
            candidates.append((len(raw_c), c_idx, cols[c_idx]))
        if not candidates:
            continue
        candidates.sort(reverse=True)
        _, q_col_idx, q_raw_cell = candidates[0]
        body = clean_question_text(q_raw_cell)
        if len(body) < 8:
            continue
        marks_val: float | None = None
        for c_idx in range(1, len(cols)):
            if c_idx == q_col_idx:
                continue
            mc = cols[c_idx].strip()
            m_num = re.fullmatch(r"\*?\*?(\d+(?:\.\d+)?)\*?\*?", mc)
            if m_num:
                val = float(m_num.group(1))
                if 0.5 <= val <= 100:
                    marks_val = val
                    break
            m_co = _CO_MARK_RE.search(mc)
            if m_co:
                val = float(m_co.group(1))
                if 0.5 <= val <= 100:
                    marks_val = val
                    break
        q_num = f"Q{qm.group(1)}"
        sub_lbl = f"({qm.group(2).lower()})" if qm.group(2) else None
        q_type = _infer_question_type(body)
        cog = _infer_cognitive_level(q_type, body)
        diff = _infer_difficulty(marks_val, q_type)
        uid, tid = _auto_map_syllabus(body, units, topics)
        drafts.append(
            PyqQuestionDraft(
                question_number=q_num,
                sub_label=sub_lbl,
                page_number=cur_page,
                question_text=body,
                marks=marks_val,
                question_type=q_type,  # type: ignore[arg-type]
                difficulty=diff,  # type: ignore[arg-type]
                cognitive_level=cog,  # type: ignore[arg-type]
                unit_id=uid,
                topic_id=tid,
            )
        )
    return drafts


def _parse_pyq_locally(
    raw_text: str,
    *,
    subject_id: str,
    subject_name: str = "",
    title_hint: str = "",
    db: Session,
) -> PyqDraftOut:
    """Fast, 100% offline parser supporting both Markdown table papers and numbered exam papers."""
    units = db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == subject_id).all()
    topics = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == subject_id).all()

    text = sanitize_page_text(raw_text or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    exam_year = infer_exam_year(text, title_hint=title_hint)
    exam_name = infer_exam_name(text, title_hint=title_hint, subject_name=subject_name)

    total_marks: float | None = None
    tm_m = _TOTAL_MARKS_RE.search(text[:2000])
    if tm_m:
        total_marks = float(tm_m.group(1))

    # 1. Try tabular question-paper layout first (keeps sub-parts + single marks cell intact!)
    table_drafts = _try_parse_table_rows(lines, units, topics)
    if len(table_drafts) >= 2:
        draft = PyqDraftOut(
            subject_id=subject_id,
            title=build_clean_paper_title(
                subject_name=subject_name, exam_name=exam_name, exam_year=exam_year, fallback=title_hint
            ),
            exam_name=exam_name,
            exam_year=exam_year,
            total_marks=total_marks,
            raw_text=text[:24000],
            parser_used="local_table",
            questions=table_drafts,
        )
        repaired, meta = auto_repair_pyq_draft(draft, subject_name=subject_name, units=units, topics=topics)
        repaired.auto_fixes = meta["fixes_applied"]
        return repaired

    # 2. Classic numbered exam papers (splits top-level Q1(a), Q1(b) — keeps inner (i), (ii), (iii) together!)
    cur_section: str | None = None
    cur_page: int | None = 1
    cur_q_num = "Q1"
    cur_sub: str | None = None
    buf: list[str] = []
    drafts: list[PyqQuestionDraft] = []

    def _flush_item(q_num: str, sub_lbl: str | None, lines_buf: list[str], pg: int | None, sec: str | None) -> None:
        raw_q = "\n".join(lines_buf).strip()
        if len(raw_q) < 10:
            return
        low = raw_q.lower()
        if any(
            p in low
            for p in (
                "all questions are compulsory",
                "time allowed",
                "due credit will be given",
                "assume suitable data",
                "candidate should write",
                "roll no",
                "instructions to candidates",
                "planck's constant",
            )
        ) and len(raw_q) < 200:
            return
        cleaned, marks = _extract_marks(raw_q)
        cleaned = clean_question_text(cleaned)
        if len(cleaned) < 8:
            return
        q_type = _infer_question_type(cleaned)
        cog = _infer_cognitive_level(q_type, cleaned)
        diff = _infer_difficulty(marks, q_type)
        uid, tid = _auto_map_syllabus(cleaned, units, topics)
        drafts.append(
            PyqQuestionDraft(
                question_number=q_num,
                sub_label=sub_lbl,
                section=sec,
                page_number=pg,
                question_text=cleaned,
                marks=marks,
                question_type=q_type,  # type: ignore[arg-type]
                difficulty=diff,  # type: ignore[arg-type]
                cognitive_level=cog,  # type: ignore[arg-type]
                unit_id=uid,
                topic_id=tid,
            )
        )

    skipping_instructions = False
    for line in lines:
        pm = _PAGE_MARKER_RE.match(line)
        if pm:
            cur_page = int(pm.group(1))
            continue

        if re.search(r"instructions?\s+to\s+candidates|^\*\*instructions", line, re.IGNORECASE):
            skipping_instructions = True
            continue

        if line == "---":
            continue

        sec_m = _SECTION_RE.match(line)
        if sec_m and len(line) < 60:
            skipping_instructions = False
            _flush_item(cur_q_num, cur_sub, buf, cur_page, cur_section)
            buf, cur_sub = [], None
            cur_section = f"Section {sec_m.group(2).upper()}"
            continue

        qm = _Q_START_RE.match(line)
        if qm:
            q_rest = qm.group(2).strip()
            # Skip instruction bullets like `(1) All questions are compulsory`
            if skipping_instructions and any(k in q_rest.lower() for k in ("compulsory", "credit", "assume suitable", "h =", "planck")):
                continue
            skipping_instructions = False
            _flush_item(cur_q_num, cur_sub, buf, cur_page, cur_section)
            cur_q_num = f"Q{qm.group(1)}"
            cur_sub = None
            sm_inline = _SUB_TOP_RE.match(q_rest)
            if sm_inline:
                cur_sub = f"({sm_inline.group(1).lower()})"
                buf = [sm_inline.group(2).strip()]
            else:
                buf = [q_rest]
            continue

        if skipping_instructions:
            continue

        # Only split top-level `(a)`, `(b)`, `(c)` sub-parts when current block already has a mark OR another independent sub-part
        sm = _SUB_TOP_RE.match(line)
        if sm and buf:
            prev_text = "\n".join(buf)
            prev_has_mark = bool(_CO_MARKS_END_RE.search(prev_text) or _MARKS_END_RE.search(prev_text))
            lbl = sm.group(1).lower()
            if prev_has_mark and lbl in ("a", "b", "c", "d", "e"):
                _flush_item(cur_q_num, cur_sub, buf, cur_page, cur_section)
                cur_sub = f"({lbl})"
                buf = [sm.group(2).strip()]
                continue

        if buf:
            buf.append(line)

    _flush_item(cur_q_num, cur_sub, buf, cur_page, cur_section)

    warnings: list[str] = []
    if not drafts:
        warnings.append(
            "Local parser found no numbered questions (e.g. 'Q1.' or table rows). "
            "Try 'Refine with AI' or add questions manually below."
        )

    draft = PyqDraftOut(
        subject_id=subject_id,
        title=build_clean_paper_title(
            subject_name=subject_name, exam_name=exam_name, exam_year=exam_year, fallback=title_hint
        ),
        exam_name=exam_name,
        exam_year=exam_year,
        total_marks=total_marks,
        raw_text=text[:24000],
        parser_used="local_regex",
        warnings=warnings,
        questions=drafts,
    )
    repaired, meta = auto_repair_pyq_draft(draft, subject_name=subject_name, units=units, topics=topics)
    repaired.auto_fixes = meta["fixes_applied"]
    return repaired


async def refine_pyq_draft_with_ai(
    db: Session,
    *,
    subject_id: str,
    raw_text: str,
    exam_name: str | None,
    exam_year: int | None,
    secret_store: SecretStore,
    job_id: str | None = None,
    document_name: str | None = None,
) -> PyqDraftOut:
    """Single-pass LLM structuring with strict parent-mark preservation + deterministic audit/repair."""
    subj = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subj:
        raise NotFoundError("Subject", subject_id)
    chat_p = get_active_chat_provider(db)
    fb_p = get_fallback_provider(db, "chat", exclude_id=chat_p.id if chat_p else None)
    attempts = [(p, p.chat_model) for p in (chat_p, fb_p) if p is not None and p.chat_model]
    if not attempts:
        raise ScoreOSError(
            "Configure a default AI chat provider in Settings → AI Providers to use Refine with AI.",
            code="missing_chat_provider",
        )

    units = db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == subject_id).all()
    topics = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == subject_id).all()
    syllabus_hint = "\n".join(
        f"U{u.unit_number}: {u.title} | "
        + ", ".join(t.title for t in topics if t.unit_id == u.id)[:180]
        for u in units[:10]
    )

    prompt_header = (
        f"Extract EVERY exam question accurately from this {subj.name} question paper chunk.\n"
        "CRITICAL RULES:\n"
        "1. `exam_name`: ONLY the exam type (e.g. 'Mid Sem', 'End Sem', 'Sessional', 'Quiz') — NEVER the subject name.\n"
        "2. `exam_year`: 4-digit year from exam date/session (e.g. '17-10-25' -> 2025).\n"
        "3. `total_marks`: Maximum Marks printed in header.\n"
        "4. NEVER duplicate a parent question's mark onto its sub-parts!\n"
        "   - If Q1 has parts (i), (ii), (iii) inside ONE table row or block sharing ONE mark (e.g. 5), "
        "return ONE question object (`question_number`: 'Q1', `sub_label`: null, `marks`: 5) with all sub-parts "
        "formatted on separate lines inside `question_text`.\n"
        "   - Only split (a) and (b) into separate objects when EACH has its OWN explicit mark, "
        "keeping each sub-part's inner (i), (ii), (iii) together with its parent stem!\n"
        "   - NEVER create orphaned rows missing their setup.\n"
        "5. Preserve exact wording and clean LaTeX math ($...$, $$...$$). Do NOT include scanner watermarks, CO/LO tags, "
        "HTML `<br>`, escaped `\\*` inside bold, or invented diagram descriptions that say 'page requests but does not display'.\n"
        "6. If a mark is uncertain, return null (never guess).\n\n"
        "Return strict JSON only:\n"
        '{"exam_name": "Mid Sem", "exam_year": 2025, "total_marks": 30, "questions": ['
        '{"question_number": "Q1", "sub_label": null, "section": "A", "page_number": 1, '
        '"question_text": "...", "marks": 5, '
        '"question_type": "numerical|derivation|definition|short_answer|long_answer|mcq|diagram|comparison|case_based|programming|explanation", '
        '"difficulty": "easy|medium|hard", "cognitive_level": "remember|understand|apply|analyze", '
        '"topic_hint": "matching syllabus topic title or null"}]}\n'
        + (f"\nSyllabus units:\n{syllabus_hint}\n" if syllabus_hint else "")
        + "\nPaper text:\n"
    )

    chunks = _chunk_paper_by_pages(raw_text, max_chars=6000)
    if not chunks:
        raise ScoreOSError("Paper text is empty.", code="pyq_empty_text")

    used_p, used_m = attempts[0]
    all_items: list[dict[str, Any]] = []
    meta_data: dict[str, Any] = {}
    total_inp_tok = 0
    total_out_tok = 0
    total_tok = 0
    any_estimated = False
    t0 = time.monotonic()

    for c_idx, chunk_text in enumerate(chunks):
        if job_id:
            pct = 45 + int(((c_idx + 1) / len(chunks)) * 28)
            await _emit_pyq_progress(
                job_id,
                title="Refining PYQ paper with AI",
                filename=document_name,
                stage_key="extract",
                message=f"Structuring chunk {c_idx + 1}/{len(chunks)} with {attempts[0][1]}…",
                progress=pct,
                tech_meta={"engine": f"LLM · {attempts[0][1]}"},
            )
        prompt = prompt_header + chunk_text
        raw_resp = ""
        usage_out: dict[str, Any] = {}
        last_err: Exception | None = None
        for p, m in attempts:
            try:
                key = secret_store.decrypt(p.encrypted_api_key)
                usage_out.clear()
                raw_resp = await complete_chat_text(
                    base_url=p.base_url,
                    api_key=key,
                    provider_type=p.provider_type,
                    model=str(m),
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.0,
                    max_tokens=4096,
                    timeout_seconds=120,
                    usage_out=usage_out,
                )
                used_p, used_m = p, m
                break
            except Exception as exc:
                last_err = exc
        if not raw_resp:
            raise ScoreOSError(f"AI refine failed: {last_err}", code="pyq_ai_refine_failed")

        inp_tok = int(usage_out.get("prompt_tokens") or estimate_tokens(prompt))
        out_tok = int(usage_out.get("completion_tokens") or estimate_tokens(raw_resp))
        total_inp_tok += inp_tok
        total_out_tok += out_tok
        total_tok += int(usage_out.get("total_tokens") or (inp_tok + out_tok))
        if not usage_out.get("prompt_tokens"):
            any_estimated = True

        chunk_data = _parse_ai_json_response(raw_resp)
        if not meta_data:
            meta_data = chunk_data
        else:
            for mk in ("exam_name", "exam_year", "total_marks"):
                if meta_data.get(mk) is None and chunk_data.get(mk) is not None:
                    meta_data[mk] = chunk_data[mk]
        all_items.extend(chunk_data.get("questions") or [])

    dur_ms = int((time.monotonic() - t0) * 1000)
    record_usage_event(
        db,
        purpose="pyq_import",
        provider_name=used_p.name,
        model=str(used_m),
        is_local=bool(used_p.is_local),
        subject_id=subject_id,
        input_tokens=total_inp_tok,
        output_tokens=total_out_tok,
        total_tokens=total_tok,
        tokens_estimated=any_estimated,
        duration_ms=dur_ms,
        commit=True,
    )

    data = {**meta_data, "questions": all_items}
    valid_types = {
        "mcq", "definition", "short_answer", "long_answer", "numerical",
        "derivation", "diagram", "comparison", "case_based", "programming", "explanation",
    }
    qs: list[PyqQuestionDraft] = []
    for item in (data.get("questions") or []):
        if not isinstance(item, dict) or not str(item.get("question_text") or "").strip():
            continue
        qtext = clean_question_text(str(item["question_text"]))
        if len(qtext) < 3:
            continue
        qtype = str(item.get("question_type") or "short_answer").lower()
        if qtype not in valid_types:
            qtype = _infer_question_type(qtext)
        diff = str(item.get("difficulty") or "medium").lower()
        if diff not in ("easy", "medium", "hard"):
            diff = "medium"
        cog = str(item.get("cognitive_level") or "understand").lower()
        if cog not in ("remember", "understand", "apply", "analyze"):
            cog = "understand"
        uid, tid = _auto_map_syllabus(f"{item.get('topic_hint') or ''} {qtext}", units, topics)
        marks_val = None
        if item.get("marks") is not None:
            try:
                v = float(item["marks"])
                if 0 < v <= 200:
                    marks_val = v
            except Exception:
                marks_val = None
        qs.append(
            PyqQuestionDraft(
                question_number=str(item.get("question_number") or "Q1")[:24],
                sub_label=str(item["sub_label"])[:16] if item.get("sub_label") else None,
                section=str(item["section"])[:48] if item.get("section") else None,
                page_number=int(item["page_number"]) if str(item.get("page_number") or "").isdigit() else None,
                question_text=qtext,
                marks=marks_val,
                question_type=qtype,  # type: ignore[arg-type]
                difficulty=diff,  # type: ignore[arg-type]
                cognitive_level=cog,  # type: ignore[arg-type]
                unit_id=uid,
                topic_id=tid,
            )
        )

    ex_name = data.get("exam_name") or exam_name
    if ex_name and ex_name.strip().lower() == subj.name.strip().lower():
        ex_name = infer_exam_name(raw_text, subject_name=subj.name)
    ex_year = (
        int(data["exam_year"])
        if str(data.get("exam_year") or "").isdigit()
        else (exam_year or infer_exam_year(raw_text))
    )
    tot_m = None
    if data.get("total_marks") is not None:
        try:
            tot_m = float(data["total_marks"])
        except Exception:
            tot_m = None

    draft = PyqDraftOut(
        subject_id=subject_id,
        title=build_clean_paper_title(subject_name=subj.name, exam_name=ex_name, exam_year=ex_year),
        exam_name=ex_name,
        exam_year=ex_year,
        total_marks=tot_m,
        raw_text=raw_text[:24000],
        parser_used=f"ai_refined:{used_m}",
        auto_refined=True,
        questions=qs,
    )

    if job_id:
        await _emit_pyq_progress(
            job_id,
            title="Auditing extracted questions",
            filename=document_name,
            stage_key="audit",
            message="Checking marks totals, sub-part duplicates & formatting…",
            progress=78,
            tech_meta={"engine": f"LLM · {used_m}", "detail": f"{len(qs)} questions"},
        )

    repaired, meta = auto_repair_pyq_draft(draft, subject_name=subj.name, units=units, topics=topics)
    repaired.auto_fixes = meta["fixes_applied"]

    if job_id:
        await _emit_pyq_progress(
            job_id,
            title="Draft ready for review",
            filename=document_name,
            stage_key="completed",
            message=f"Prepared {len(repaired.questions)} question(s) · {len(repaired.audit_issues)} notice(s)",
            progress=100,
            done=True,
            duration_ms=dur_ms,
            tech_meta={"engine": f"LLM · {used_m}"},
        )
    return repaired


async def preview_pyq_import(
    db: Session,
    *,
    subject_id: str,
    settings: Settings,
    secret_store: SecretStore,
    document_id: str | None = None,
    raw_text: str | None = None,
    upload: UploadFile | None = None,
    title_hint: str | None = None,
    auto_refine: bool = True,
    job_id: str | None = None,
) -> PyqDraftOut:
    t0 = time.monotonic()
    subj = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subj:
        raise NotFoundError("Subject", subject_id)

    collected_text = ""
    doc_name: str | None = None
    linked_doc_id: str | None = None
    parser_note = "local_regex"

    await _emit_pyq_progress(
        job_id,
        title="Importing PYQ paper",
        filename=title_hint or "PYQ paper",
        stage_key="source",
        message="Reading question paper source…",
        progress=12,
        tech_meta={"engine": "Library / Upload / Text"},
    )

    # 1. Reuse already-parsed Library document (0× double Vision cost!)
    if document_id:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            raise NotFoundError("Document", document_id)
        linked_doc_id = doc.id
        doc_name = doc.original_filename
        await _emit_pyq_progress(
            job_id,
            title="Importing PYQ from Library",
            filename=doc_name,
            stage_key="read",
            message=f"Reusing {doc.page_count} parsed page(s) (0× Vision cost)…",
            progress=28,
            tech_meta={"engine": "Library reuse", "pages": doc.page_count},
        )
        pages = (
            db.query(DocumentPage)
            .filter(DocumentPage.document_id == doc.id)
            .order_by(DocumentPage.page_number)
            .all()
        )
        parts = [f"<!-- page:{p.page_number} -->\n{p.text_content or ''}" for p in pages if p.text_content]
        collected_text = "\n\n".join(parts)
        if not title_hint:
            title_hint = re.sub(r"\.[^.]+$", "", doc.original_filename)
        parser_note = "library_reuse"

    # 2. Fresh upload / pasted screenshot image
    elif upload is not None:
        content = await read_upload_limited(upload, settings.max_upload_bytes)
        if not content:
            raise ScoreOSError("Uploaded file is empty.", code="empty_file")
        safe_name, ext, mime_type, sha = validate_upload(
            upload.filename or "pyq_paper",
            content,
            settings.max_upload_bytes,
            declared_mime=upload.content_type,
        )
        doc_name = safe_name
        if not title_hint:
            title_hint = re.sub(r"\.[^.]+$", "", safe_name)

        existing = (
            db.query(Document)
            .filter(Document.sha256_hash == sha, Document.status == "completed")
            .first()
        )
        if existing:
            linked_doc_id = existing.id
            pages = (
                db.query(DocumentPage)
                .filter(DocumentPage.document_id == existing.id)
                .order_by(DocumentPage.page_number)
                .all()
            )
            collected_text = "\n\n".join(
                f"<!-- page:{p.page_number} -->\n{p.text_content or ''}" for p in pages if p.text_content
            )
            await _emit_pyq_progress(
                job_id,
                title="Importing PYQ paper",
                filename=safe_name,
                stage_key="read",
                message=f"Found existing Library copy ({len(pages)}p) — skipping duplicate Vision…",
                progress=32,
                tech_meta={"engine": "Dedup reuse", "pages": len(pages)},
            )
        else:
            new_id = str(uuid.uuid4())
            folder = settings.uploads_dir / new_id
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / safe_name
            dest.write_bytes(content)
            rel_path = dest.relative_to(settings.data_dir).as_posix()

            doc = Document(
                id=new_id,
                subject_id=subject_id,
                original_filename=safe_name,
                stored_path=rel_path,
                mime_type=mime_type,
                file_ext=ext,
                file_size=len(content),
                sha256_hash=sha,
                category="pyq",
                status="processing",
                progress=20,
            )
            db.add(doc)
            db.commit()
            db.refresh(doc)
            linked_doc_id = doc.id

            await _emit_pyq_progress(
                job_id,
                title="Reading PYQ pages",
                filename=safe_name,
                stage_key="read",
                message="Preparing pages & checking Vision capability…",
                progress=28,
                tech_meta={"engine": "Vision AI / PDFium"},
            )

            vision_fn = None
            img_p = get_active_image_provider(db)
            if img_p and img_p.image_model:
                v_key = secret_store.decrypt(img_p.encrypted_api_key)
                cap = await asyncio.to_thread(
                    check_model_image_capability,
                    base_url=img_p.base_url,
                    api_key=v_key,
                    model=img_p.image_model,
                    provider_type=img_p.provider_type,
                )
                if cap.capable is not False:
                    def _vcall(img_path):
                        return transcribe_page_with_vision(
                            img_path,
                            base_url=img_p.base_url,
                            api_key=v_key,
                            model=img_p.image_model or "",
                            timeout_seconds=max(int(img_p.timeout_seconds or 300), 180),
                            provider_type=img_p.provider_type,
                        )
                    vision_fn = _vcall

            parsed = await asyncio.to_thread(
                parse_document,
                file_path=dest,
                file_ext=ext,
                document_id=doc.id,
                data_dir=settings.data_dir,
                assets_dir=settings.extracted_assets_dir,
                vision_fn=vision_fn if (ext in IMAGE_EXTENSIONS or vision_fn) else None,
                vision_max_workers=(
                    1 if (img_p and (img_p.is_local or img_p.provider_type in ("ollama", "lm_studio"))) else 6
                ),
            )
            doc.page_count = parsed.page_count
            doc.word_count = parsed.word_count
            doc.status = "completed"
            doc.progress = 100
            for p in parsed.pages:
                db.add(
                    DocumentPage(
                        document_id=doc.id,
                        page_number=p.page_number,
                        text_content=p.text_content,
                        preview_path=p.preview_relative_path,
                        extraction_method=p.extraction_method,
                    )
                )
            db.commit()
            collected_text = "\n\n".join(
                f"<!-- page:{p.page_number} -->\n{p.text_content or ''}" for p in parsed.pages if p.text_content
            )
    else:
        collected_text = (raw_text or "").strip()

    if not collected_text.strip():
        await _emit_pyq_progress(
            job_id,
            title="PYQ extraction failed",
            filename=doc_name,
            stage_key="read",
            message="No readable text extracted",
            progress=0,
            done=True,
            error="No readable text was extracted. Paste text manually or assign a Vision model in Settings → AI Providers.",
        )
        raise ScoreOSError(
            "No readable text was extracted. Paste text manually or assign a Vision model in Settings → AI Providers.",
            code="pyq_empty_text",
        )

    await _emit_pyq_progress(
        job_id,
        title="Extracting PYQ questions",
        filename=doc_name,
        stage_key="extract",
        message="Parsing questions, marks & syllabus mappings…",
        progress=48,
        tech_meta={"engine": parser_note},
    )

    draft = _parse_pyq_locally(
        collected_text,
        subject_id=subject_id,
        subject_name=subj.name,
        title_hint=title_hint or f"{subj.name} PYQ",
        db=db,
    )
    draft.document_id = linked_doc_id
    draft.document_name = doc_name
    draft.parser_used = f"{parser_note}+{draft.parser_used}" if document_id else draft.parser_used

    # Auto-refine with AI when importing from Library (or explicitly requested) and a Chat LLM exists!
    should_auto_refine = auto_refine and bool(document_id or upload is not None)
    chat_p = get_active_chat_provider(db) if should_auto_refine else None
    if should_auto_refine and chat_p and chat_p.chat_model:
        try:
            refined = await refine_pyq_draft_with_ai(
                db,
                subject_id=subject_id,
                raw_text=collected_text,
                exam_name=draft.exam_name,
                exam_year=draft.exam_year,
                secret_store=secret_store,
                job_id=job_id,
                document_name=doc_name,
            )
            refined.document_id = linked_doc_id
            refined.document_name = doc_name
            refined.auto_refined = True
            return refined
        except Exception as exc:
            logger.warning("Auto-refine skipped (using local parser): %s", exc)
            draft.warnings.append(f"Auto-AI refine unavailable ({exc}); used local parser.")

    await _emit_pyq_progress(
        job_id,
        title="Auditing extracted questions",
        filename=doc_name,
        stage_key="audit",
        message=f"Audited {len(draft.questions)} question(s) — checking marks & formatting…",
        progress=82,
        tech_meta={"engine": draft.parser_used},
    )

    subj_topics = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == subject_id).all()
    draft.audit_issues = audit_pyq_draft(draft, subject_name=subj.name, topics=subj_topics)
    dur_ms = int((time.monotonic() - t0) * 1000)

    await _emit_pyq_progress(
        job_id,
        title="PYQ draft ready",
        filename=doc_name,
        stage_key="completed",
        message=f"Extracted {len(draft.questions)} question(s) · {len(draft.audit_issues)} audit note(s)",
        progress=100,
        done=True,
        duration_ms=dur_ms,
        tech_meta={"engine": draft.parser_used},
    )
    return draft


def _q_match_key(q_num: str | None, sub_lbl: str | None) -> tuple[str, str]:
    num = (q_num or "").strip().upper()
    sub = re.sub(r"\s+", "", (sub_lbl or "").strip().lower())
    return (num, sub)


async def commit_pyq_paper(
    db: Session,
    payload: PyqCommitRequest,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
    job_id: str | None = None,
    replace_same_doc: bool = True,
    target_paper_id: str | None = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    subj = db.query(Subject).filter(Subject.id == payload.subject_id).first()
    if not subj:
        raise NotFoundError("Subject", payload.subject_id)
    if not payload.questions:
        raise ScoreOSError("Add at least one question before saving the paper.", code="empty_questions")

    await _emit_pyq_progress(
        job_id,
        title="Saving PYQ paper",
        filename=payload.title,
        stage_key="audit",
        message="Cleaning formatting & verifying marks before saving…",
        progress=25,
    )

    clean_title = build_clean_paper_title(
        subject_name=subj.name,
        exam_name=payload.exam_name,
        exam_year=payload.exam_year,
        fallback=payload.title.strip(),
    )
    exam_name = payload.exam_name
    if exam_name and exam_name.strip().lower() == subj.name.strip().lower():
        exam_name = None

    async with _get_subject_lock(payload.subject_id):
        paper: PyqPaper | None = None
        if target_paper_id:
            paper = (
                db.query(PyqPaper)
                .filter(PyqPaper.id == target_paper_id, PyqPaper.subject_id == payload.subject_id)
                .first()
            )
        if paper is None and replace_same_doc and payload.document_id:
            paper = (
                db.query(PyqPaper)
                .filter(
                    PyqPaper.subject_id == payload.subject_id,
                    PyqPaper.document_id == payload.document_id,
                )
                .order_by(PyqPaper.created_at)
                .first()
            )

        if paper is None:
            paper = PyqPaper(
                subject_id=payload.subject_id,
                document_id=payload.document_id,
                title=payload.title.strip() or clean_title,
                exam_name=exam_name,
                exam_year=payload.exam_year,
                semester_label=payload.semester_label,
                total_marks=payload.total_marks,
                duration_minutes=payload.duration_minutes,
                instructions=payload.instructions,
                status="verified",
                parser_used=payload.parser_used,
            )
            db.add(paper)
            db.flush()
            existing_by_key: dict[tuple[str, str], list[PyqQuestion]] = {}
        else:
            # Update existing paper IN PLACE — preserves paper.id, attempts, flags & missed_count!
            paper.document_id = payload.document_id if payload.document_id is not None else paper.document_id
            paper.title = payload.title.strip() or clean_title
            paper.exam_name = exam_name
            paper.exam_year = payload.exam_year
            paper.semester_label = payload.semester_label
            paper.total_marks = payload.total_marks
            paper.duration_minutes = payload.duration_minutes
            paper.instructions = payload.instructions
            paper.status = "verified"
            paper.parser_used = payload.parser_used
            existing_by_key = {}
            for eq in (
                db.query(PyqQuestion)
                .filter(PyqQuestion.paper_id == paper.id)
                .order_by(PyqQuestion.sort_order)
                .all()
            ):
                existing_by_key.setdefault(_q_match_key(eq.question_number, eq.sub_label), []).append(eq)

        saved_qs: list[PyqQuestion] = []
        matched_ids: set[str] = set()
        for idx, q in enumerate(payload.questions):
            qtext = clean_question_text(q.question_text)
            if len(qtext) < 3:
                continue
            q_num = q.question_number or f"Q{idx + 1}"
            key = _q_match_key(q_num, q.sub_label)
            pool = existing_by_key.get(key)
            if pool:
                row = pool.pop(0)
                text_changed = (row.question_text or "").strip() != qtext
                row.unit_id = q.unit_id
                row.topic_id = q.topic_id
                row.question_number = q_num
                row.sub_label = q.sub_label
                row.section = q.section
                row.page_number = q.page_number
                row.question_text = qtext
                row.marks = q.marks
                row.question_type = q.question_type
                row.difficulty = q.difficulty
                row.cognitive_level = q.cognitive_level
                row.solution_notes = q.solution_notes
                row.sort_order = idx
                if text_changed:
                    row.is_embedded = False
                matched_ids.add(row.id)
                saved_qs.append(row)
            else:
                row = PyqQuestion(
                    paper_id=paper.id,
                    subject_id=payload.subject_id,
                    unit_id=q.unit_id,
                    topic_id=q.topic_id,
                    question_number=q_num,
                    sub_label=q.sub_label,
                    section=q.section,
                    page_number=q.page_number,
                    question_text=qtext,
                    marks=q.marks,
                    question_type=q.question_type,
                    difficulty=q.difficulty,
                    cognitive_level=q.cognitive_level,
                    origin="pyq",
                    solution_notes=q.solution_notes,
                    sort_order=idx,
                    verified=False,
                    review_status="needs_review",
                )
                db.add(row)
                saved_qs.append(row)

        # Remove only questions that no longer exist in the updated paper
        for leftover_list in existing_by_key.values():
            for old_q in leftover_list:
                if old_q.id not in matched_ids:
                    vector_store.delete_pyq_point(old_q.id)
                    db.delete(old_q)

        db.flush()
        from app.services.pyq import ANALYTICS_VERSION
        from app.services.pyq.dedup import recompute_duplicate_pairs
        from app.services.pyq.extractor import (
            evaluate_paper_completeness,
            populate_question_verification_metadata,
        )
        from app.services.pyq.mapper import auto_map_subject_questions

        paper.analytics_version = ANALYTICS_VERSION
        populate_question_verification_metadata(db, paper)
        paper_id_val = paper.id
        paper_title_val = paper.title
        paper_doc_id_val = paper.document_id
        log_activity(
            db,
            event_type="pyq_imported",
            entity_type="pyq_paper",
            entity_id=paper_id_val,
            subject_id=payload.subject_id,
            title=f"Saved PYQ paper: {paper_title_val} ({len(saved_qs)} questions)",
        )
        db.commit()
        db.expire_all()

        from app.services.pyq_service import invalidate_paper_audit_cache

        invalidate_paper_audit_cache(paper_id_val)

        await _emit_pyq_progress(
            job_id,
            title="Indexing PYQ embeddings",
            filename=paper_title_val,
            stage_key="embed",
            message="Embedding new/changed questions locally into scoreos_pyq_d384…",
            progress=60,
            tech_meta={"engine": "FastEmbed (offline)"},
        )

        all_subject_qs = db.query(PyqQuestion).filter(PyqQuestion.subject_id == payload.subject_id).all()
        vec_map, emb_model = await embed_pyq_questions(
            db, all_subject_qs, vector_store=vector_store, secret_store=secret_store
        )

        await _emit_pyq_progress(
            job_id,
            title="Mapping syllabus & detecting duplicates",
            filename=paper_title_val,
            stage_key="cluster",
            message="Running multi-topic mapping, duplicate scoring & completeness check…",
            progress=85,
            tech_meta={"engine": "Deterministic engines"},
        )

        # Preserve any manually locked or explicitly supplied question->topic mappings!
        auto_map_subject_questions(
            db,
            payload.subject_id,
            paper_id=paper_id_val,
            vectors_by_qid=vec_map,
            preserve_existing_topic=True,
        )
        dups_count = recompute_duplicate_pairs(
            db,
            payload.subject_id,
            vectors_by_qid=vec_map,
            embedding_model=emb_model,
        )
        clusters_count = recompute_subject_clusters(
            db, subject_id=payload.subject_id, vectors_by_qid=vec_map, embedding_model=emb_model
        )
        fresh_paper = db.query(PyqPaper).filter(PyqPaper.id == paper_id_val).first()
        if fresh_paper:
            evaluate_paper_completeness(db, fresh_paper)
            db.commit()
    dur_ms = int((time.monotonic() - t0) * 1000)

    await _emit_pyq_progress(
        job_id,
        title="PYQ paper saved!",
        filename=paper_title_val,
        stage_key="completed",
        message=f"Saved {len(saved_qs)} question(s) · {len(vec_map)} embedded · {clusters_count} cross-paper group(s)",
        progress=100,
        done=True,
        duration_ms=dur_ms,
        paper_id=paper_id_val,
        document_id=paper_doc_id_val,
        tech_meta={"embedding": f"{len(vec_map)} in Qdrant"},
    )

    return {
        "paper_id": paper_id_val,
        "title": paper_title_val,
        "questions_saved": len(saved_qs),
        "embedded_count": len(vec_map),
        "clusters_found": clusters_count,
        "duplicates_found": dups_count,
    }


async def auto_repair_saved_paper(
    db: Session,
    paper_id: str,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
) -> dict[str, Any]:
    """0-token in-place audit & repair for an already-saved PYQ paper."""
    paper = db.query(PyqPaper).filter(PyqPaper.id == paper_id).first()
    if not paper:
        raise NotFoundError("PYQ paper", paper_id)
    subj = db.query(Subject).filter(Subject.id == paper.subject_id).first()
    units = db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == paper.subject_id).all()
    topics = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == paper.subject_id).all()
    raw_text = ""
    if paper.document_id:
        pages = (
            db.query(DocumentPage.text_content)
            .filter(DocumentPage.document_id == paper.document_id)
            .order_by(DocumentPage.page_number)
            .all()
        )
        raw_text = "\n\n".join(str(r[0] or "") for r in pages if r[0])[:24000]
    qs = db.query(PyqQuestion).filter(PyqQuestion.paper_id == paper.id).order_by(PyqQuestion.sort_order).all()
    draft = PyqDraftOut(
        subject_id=paper.subject_id,
        document_id=paper.document_id,
        title=paper.title,
        exam_name=paper.exam_name,
        exam_year=paper.exam_year,
        total_marks=paper.total_marks,
        raw_text=raw_text,
        parser_used=paper.parser_used,
        questions=[
            PyqQuestionDraft(
                question_number=q.question_number,
                sub_label=q.sub_label,
                section=q.section,
                page_number=q.page_number,
                question_text=q.question_text,
                marks=q.marks,
                question_type=q.question_type,  # type: ignore[arg-type]
                difficulty=q.difficulty,  # type: ignore[arg-type]
                cognitive_level=q.cognitive_level,  # type: ignore[arg-type]
                unit_id=q.unit_id,
                topic_id=q.topic_id,
                solution_notes=q.solution_notes,
            )
            for q in qs
        ],
    )
    repaired, meta = auto_repair_pyq_draft(
        draft, subject_name=subj.name if subj else "", units=units, topics=topics
    )
    req = PyqCommitRequest(
        subject_id=paper.subject_id,
        document_id=paper.document_id,
        title=repaired.title,
        exam_name=repaired.exam_name,
        exam_year=repaired.exam_year,
        total_marks=repaired.total_marks,
        parser_used=paper.parser_used,
        questions=repaired.questions,
    )
    res = await commit_pyq_paper(
        db,
        req,
        vector_store=vector_store,
        secret_store=secret_store,
        replace_same_doc=bool(paper.document_id),
        target_paper_id=paper.id,
    )
    res["fixes_applied"] = meta["fixes_applied"]
    res["remaining_issues"] = len([i for i in repaired.audit_issues if i.severity in ("error", "warning")])
    return res


async def auto_import_pyq_from_document(
    db: Session,
    doc: Document,
    *,
    settings: Settings,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
    replace_existing: bool = False,
    target_paper_id: str | None = None,
) -> dict[str, Any] | None:
    """Automatically extracts & imports a Library document tagged `category='pyq'` + `subject_id`."""
    if doc.category != "pyq" or not doc.subject_id or doc.status != "completed":
        return None
    from app.services.pyq_service import is_pyq_module_enabled

    if not is_pyq_module_enabled(db):
        return None

    existing = (
        db.query(PyqPaper)
        .filter(PyqPaper.document_id == doc.id, PyqPaper.subject_id == doc.subject_id)
        .first()
    )
    if existing and not replace_existing:
        return None

    job_id = f"pyq-auto-{doc.id[:8]}"
    draft = await preview_pyq_import(
        db,
        subject_id=doc.subject_id,
        settings=settings,
        secret_store=secret_store,
        document_id=doc.id,
        auto_refine=True,
        job_id=job_id,
    )
    if not draft.questions:
        return None

    commit_req = PyqCommitRequest(
        subject_id=draft.subject_id,
        document_id=doc.id,
        title=draft.title,
        exam_name=draft.exam_name,
        exam_year=draft.exam_year,
        total_marks=draft.total_marks,
        parser_used=f"auto:{draft.parser_used}",
        questions=draft.questions,
    )
    return await commit_pyq_paper(
        db,
        commit_req,
        vector_store=vector_store,
        secret_store=secret_store,
        job_id=job_id,
        replace_same_doc=replace_existing,
        target_paper_id=target_paper_id or (existing.id if existing else None),
    )
