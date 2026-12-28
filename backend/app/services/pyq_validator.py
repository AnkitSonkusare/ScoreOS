"""Deterministic PYQ extraction quality auditor, multi-topic matcher & auto-repair engine.

Zero-token safety net that inspects every parsed/AI-refined PYQ paper for:
- Parent marks duplicated across sub-parts (e.g. Q1(i)=5, Q1(ii)=5, Q1(iii)=5 when Q1 is 5M total)
- Independent sub-parts accidentally merged (handles LaTeX `5(\\text{CO2/L3})` & `5(\\text{CO3,4/L3})`)
- Extracted sum of marks exceeding or falling short of paper total_marks
- Missed questions / sub-parts compared against raw paper numbering and CO/mark tags
- Orphaned sub-part fragments lacking context ('Find the distance between them.')
- Duplicate question entries within the same paper
- Garbled Markdown / escaped '\\*' / stray HTML tags / hallucinated diagram blocks / watermarks
- Exam title duplicating the subject name
- Unbalanced LaTeX '$' / '$$' delimiters
- IDF-weighted multi-topic syllabus matching & TOPIC_MISMATCH detection
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from typing import Any

from app.schemas.pyq import PyqAuditIssue, PyqDraftOut, PyqQuestionDraft

_WATERMARK_RE = re.compile(
    r"(?:^|\n)\s*(?:scanned\s+with\s+[^\n]+|camscanner[^\n]*|oken\s+scanner[^\n]*|page\s+\d+\s+of\s+\d+|contd\.?|jxkw/[^\s]+)\s*(?=\n|$)",
    re.IGNORECASE,
)
_HALLUCINATED_FIG_RE = re.compile(
    r"\*\*Figure\s*/\s*Diagram:\*\*\s*(?:The page requests \(but does not itself display\)[\s\S]*?)(?=\n\n---|\n\n\*\*\d|\n\n#|\Z)",
    re.IGNORECASE,
)
_HANDWRITTEN_NOTE_RE = re.compile(
    r"\[(?:faint\s+)?handwritten\s+[^\]]*\]|\*\(handwritten\s+note:[^\n]*?\)\*",
    re.IGNORECASE,
)
_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)

# Matches 5(CO1/L2), 5(\text{CO2/L3}), 5(\text{CO3,4/L3}), 5 (CO-1/L3), etc.
_CO_MARK_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*\(\s*(?:\\text\{\s*)?CO\s*[-–]?\s*\d+(?:\s*[,&/]\s*\d+)*(?:\s*/\s*L\s*\d+)?\s*\}?\s*\)",
    re.IGNORECASE,
)
_CO_MARK_STRIP_RE = re.compile(
    r"(?:\\q?quad|\s)*\d+(?:\.\d+)?\s*\(\s*(?:\\text\{\s*)?CO\s*[-–]?\s*\d+(?:\s*[,&/]\s*\d+)*(?:\s*/\s*L\s*\d+)?\s*\}?\s*\)\s*$",
    re.IGNORECASE,
)
_ORPHAN_START_RE = re.compile(
    r"^(?:comment\s+on\s+the\s+results?|find\s+the\s+(?:distance|angle|sum|difference|ratio|product)\s+between\s+(?:them|these|the\s+two)|"
    r"(?:calculate|find|determine|show|prove|express|verify|check)\s+(?:its|their|this|these|the\s+above)|"
    r"what\s+inference\s+can\s+you\s+draw|explain\s+(?:the\s+above|it|this)|draw\s+(?:its|their|the\s+above))\b",
    re.IGNORECASE,
)
_EXAM_TYPE_RE = re.compile(
    r"\b(end[\s\-]?sem(?:ester)?(?:\s+exam(?:ination)?)?|mid[\s\-]?sem(?:ester)?(?:\s+exam(?:ination)?)?|"
    r"sessional(?:\s+\d+)?|unit\s+test(?:\s+\d+)?|internal\s+test|final\s+exam(?:ination)?|quiz\s*\d*|re[\s\-]?exam|supplementary)\b",
    re.IGNORECASE,
)
_DATE_YEAR_2DIGIT_RE = re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.](\d{2})\b")
_YEAR_4DIGIT_RE = re.compile(r"\b(20[0-3]\d|199\d)\b")
_CHOICE_RULE_RE = re.compile(
    r"\b(?:solve|attempt|answer)\s+any\s+(one|two|three|four|five|six|seven|\d+)\b|\bOR\b",
    re.IGNORECASE,
)

_TOPIC_STOP = {
    "and", "or", "the", "of", "in", "to", "for", "with", "on", "at", "by", "from", "an", "a",
    "its", "their", "brief", "introduction", "definitions", "definition", "properties", "property",
    "applications", "application", "equivalent", "using", "based", "two", "one", "basic", "overview",
}


def _fold_text(text: str) -> str:
    """Generic Unicode diacritic folding + lowercase + whitespace/hyphen normalization."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_ish = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_ish.lower()).strip()


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _normalize_q_num(raw: str) -> str:
    s = (raw or "Q1").strip().upper()
    m = re.match(r"^(?:Q(?:UESTION)?\.?\s*)?(\d{1,2})\b", s)
    return f"Q{m.group(1)}" if m else s[:24]


def _normalize_sub_label(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    tokens = re.findall(r"[a-zA-Z0-9]+", s)
    if not tokens:
        return None
    return "".join(f"({t.lower()})" for t in tokens)[:16]


def clean_question_text(text: str) -> str:
    """Normalizes Vision/Markdown artifacts inside extracted question text."""
    s = (text or "").replace("\r\n", "\n")
    s = _BR_TAG_RE.sub("\n", s)
    s = re.sub(r"&nbsp;|&#0*160;|&#x0*a0;", " ", s, flags=re.IGNORECASE)
    s = _HALLUCINATED_FIG_RE.sub("", s)
    s = _WATERMARK_RE.sub("", s)
    s = _HANDWRITTEN_NOTE_RE.sub("", s)
    parts = re.split(r"(\$\$[\s\S]*?\$\$|\$[^$\n]+\$)", s)
    cleaned_parts: list[str] = []
    for p in parts:
        if p.startswith("$"):
            cleaned_parts.append(p)
        else:
            p = p.replace(r"\*", "∗")
            p = _CO_MARK_STRIP_RE.sub("", p)
            p = re.sub(r"\s+\|\s*CO\s*\-?\s*\d+.*$", "", p, flags=re.IGNORECASE)
            cleaned_parts.append(p)
    s = "".join(cleaned_parts)
    # Also strip trailing CO tag stuck directly after whitespace/end across lines
    s = _CO_MARK_STRIP_RE.sub("", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def infer_exam_name(raw_text: str, title_hint: str = "", subject_name: str = "") -> str | None:
    blob = f"{title_hint}\n{raw_text[:1500]}"
    m = _EXAM_TYPE_RE.search(blob)
    if m:
        hit = m.group(1).lower()
        if "mid" in hit:
            return "Mid Sem"
        if "end" in hit or "final" in hit:
            return "End Sem"
        if "sessional" in hit:
            return "Sessional"
        if "unit" in hit:
            return m.group(1).title()
        if "quiz" in hit:
            return m.group(1).title()
        if "supp" in hit:
            return "Supplementary"
        if "re" in hit:
            return "Re-Exam"
        return m.group(1).title()
    return None


def infer_exam_year(raw_text: str, title_hint: str = "") -> int | None:
    m = _YEAR_4DIGIT_RE.search(title_hint or "")
    if m:
        yr = int(m.group(1))
        if 1995 <= yr <= 2035:
            return yr
    header = (raw_text or "")[:1500]
    dm = _DATE_YEAR_2DIGIT_RE.search(header)
    if dm:
        yy = int(dm.group(1))
        if 0 <= yy <= 35:
            return 2000 + yy
    for m2 in _YEAR_4DIGIT_RE.finditer(header):
        yr = int(m2.group(1))
        ctx = header[max(0, m2.start() - 25) : m2.start()].lower()
        if "rev" in ctx or "clause" in ctx:
            continue
        if 1995 <= yr <= 2035:
            return yr
    return None


def build_clean_paper_title(
    *,
    subject_name: str,
    exam_name: str | None,
    exam_year: int | None,
    fallback: str = "",
) -> str:
    subj = (subject_name or "").strip()
    ex = (exam_name or "").strip()
    if ex and subj and (ex.lower() == subj.lower() or ex.lower() in subj.lower()):
        ex = ""
    parts: list[str] = []
    if subj:
        parts.append(subj)
    tail = " ".join(p for p in [ex, str(exam_year) if exam_year else ""] if p).strip()
    if tail:
        parts.append(tail)
    title = " · ".join(parts).strip()
    return title or fallback.strip() or "PYQ Paper"


def format_paper_label(
    *,
    exam_name: str | None,
    exam_year: int | None,
    title: str = "",
    subject_name: str | None = None,
) -> str:
    ex = (exam_name or "").strip()
    if ex and subject_name and ex.lower() == subject_name.strip().lower():
        ex = ""
    if ex and exam_year:
        return f"{ex} {exam_year}"
    if ex:
        return ex
    t = (title or "").strip()
    if "·" in t:
        tail = t.split("·")[-1].strip()
        if tail:
            return tail
    if t and subject_name and t.lower().startswith(subject_name.strip().lower()):
        tail = t[len(subject_name) :].strip(" -·:")
        if tail:
            return tail
    if t:
        return t[:32]
    return f"PYQ {exam_year}" if exam_year else "PYQ Paper"


def build_paper_labels_map(papers: list[Any], subjects_by_id: dict[str, str] | None = None) -> dict[str, str]:
    labels: dict[str, str] = {}
    counts: dict[str, int] = defaultdict(int)
    for p in papers:
        sname = subjects_by_id.get(p.subject_id) if subjects_by_id else None
        base = format_paper_label(
            exam_name=p.exam_name,
            exam_year=p.exam_year,
            title=p.title,
            subject_name=sname,
        )
        counts[base] += 1
        labels[p.id] = base
    seen_num: dict[str, int] = defaultdict(int)
    for p in papers:
        base = labels[p.id]
        if counts[base] > 1:
            seen_num[base] += 1
            labels[p.id] = f"{base} #{seen_num[base]}"
    return labels


def _tokenize_topic(text: str) -> set[str]:
    low = _fold_text(text).replace("-", " ")
    return {t for t in re.findall(r"[a-z]{3,}", low) if t not in _TOPIC_STOP}


def _cosine_vec(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def match_all_syllabus_topics(
    question_text: str,
    topics: list[Any],
    *,
    max_results: int = 4,
    question_vector: list[float] | None = None,
    topic_vectors: dict[str, list[float]] | None = None,
    embedding_floor: float = 0.88,
) -> list[tuple[float, Any]]:
    """Generic normalized token/IDF overlap + optional embedding similarity against SyllabusTopic titles."""
    if not question_text or not topics:
        return []
    q_low = _fold_text(question_text)
    q_plain = q_low.replace("-", " ")
    q_tokens = _tokenize_topic(question_text)

    # Precompute document frequency across syllabus topics (rare words score higher automatically)
    df: dict[str, int] = defaultdict(int)
    t_tokens_list: list[set[str]] = []
    for t in topics:
        tt = _tokenize_topic(t.title)
        t_tokens_list.append(tt)
        for w in tt:
            df[w] += 1
    n_topics = max(1, len(topics))

    scored: list[tuple[float, Any]] = []
    for t, t_toks in zip(topics, t_tokens_list):
        t_low = _fold_text(t.title)
        t_plain = t_low.replace("-", " ")
        score = 0.0
        # Exact full-title phrase match
        if len(t_plain) >= 5 and t_plain in q_plain:
            score += 6.0
        # Generic IDF-weighted token overlap
        if t_toks:
            shared = q_tokens & t_toks
            if shared:
                idf_sum = sum(math.log((n_topics + 1) / (df[w] + 0.5)) + 0.5 for w in shared)
                ratio = len(shared) / len(t_toks)
                if len(shared) >= 2 or (len(shared) == 1 and df[next(iter(shared))] <= 2 and ratio >= 0.4):
                    score += idf_sum * (0.4 + 0.6 * ratio)
        # Optional embedding similarity boost when caller supplies precomputed vectors
        if question_vector and topic_vectors and t.id in topic_vectors:
            tv = topic_vectors[t.id]
            if len(tv) == len(question_vector):
                sim = _cosine_vec(question_vector, tv)
                if sim >= embedding_floor:
                    score += 3.0 * ((sim - embedding_floor) / max(0.01, 1.0 - embedding_floor)) + 2.2
        if score >= 2.2:
            scored.append((round(score, 3), t))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:max_results]


def pick_best_syllabus_topic(
    text: str,
    units: list[Any],
    topics: list[Any],
) -> tuple[str | None, str | None]:
    """Returns `(unit_id, topic_id)` for the most specific matching syllabus topic/unit."""
    hits = match_all_syllabus_topics(text, topics, max_results=1)
    if hits:
        best_t = hits[0][1]
        return best_t.unit_id, best_t.id
    q_tokens = _tokenize_topic(text)
    best_u: tuple[float, Any] | None = None
    for u in units:
        ut = _tokenize_topic(u.title)
        if not ut:
            continue
        ratio = len(q_tokens & ut) / len(ut)
        if ratio >= 0.5 and (best_u is None or ratio > best_u[0]):
            best_u = (ratio, u)
    return (best_u[1].id, None) if best_u else (None, None)


def _parent_group_key(q: PyqQuestionDraft) -> str:
    qn = _normalize_q_num(q.question_number)
    sub = _normalize_sub_label(q.sub_label) or ""
    tokens = re.findall(r"\([a-z0-9]+\)", sub)
    if len(tokens) >= 2:
        return f"{qn}{tokens[0]}"
    return qn


def _looks_like_orphan(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False
    if _ORPHAN_START_RE.search(s):
        return True
    if len(s) < 28 and re.search(r"\b(it|them|this|these|above|results?)\b", s, re.IGNORECASE):
        return True
    return False


def _has_unbalanced_math(text: str) -> bool:
    s = (text or "").replace(r"\$", "")
    if s.count("$$") % 2 == 1:
        return True
    s_no_disp = re.sub(r"\$\$[\s\S]*?\$\$", "", s)
    return s_no_disp.count("$") % 2 == 1


def _extract_question_raw_slice(raw_text: str, q_num: str) -> str:
    n_match = re.search(r"\d+", q_num)
    if not n_match or not raw_text:
        return ""
    num = int(n_match.group(0))
    row_re = re.compile(rf"^\|\s*\*?\*?Q?\.?\s*{num}\*?\*?\s*\|[^\n]*$", re.IGNORECASE | re.MULTILINE)
    rm = row_re.search(raw_text)
    if rm:
        return rm.group(0)
    start_re = re.compile(rf"(?:^|\n)\s*(?:#+\s*|\*\*)?(?:Q(?:uestion)?\.?\s*)?{num}\s*[.):\-–]\*?\*?\s+", re.IGNORECASE)
    sm = start_re.search(raw_text)
    if not sm:
        return ""
    end_re = re.compile(rf"(?:^|\n)\s*(?:#+\s*|\*\*)?(?:Q(?:uestion)?\.?\s*)?{num + 1}\s*[.):\-–]\*?\*?\s+", re.IGNORECASE)
    em = end_re.search(raw_text, sm.end())
    return raw_text[sm.start() : em.start()] if em else raw_text[sm.start() : sm.start() + 3000]


def _count_mark_tokens_in_slice(q_slice: str, mark_val: float | None = None) -> int:
    """Counts distinct CO/bracketed mark tags inside a question slice (handles `\\text{CO3,4/L3}`)."""
    if not q_slice:
        return 0
    co_hits = _CO_MARK_RE.findall(q_slice)
    if mark_val is not None:
        co_hits = [m for m in co_hits if abs(float(m) - mark_val) < 0.01]
    if co_hits:
        return len(co_hits)
    if mark_val is not None:
        ms = str(int(mark_val)) if mark_val.is_integer() else str(mark_val)
        return len(re.findall(rf"[\[(]\s*{re.escape(ms)}\s*(?:marks?|m)?\s*[\])]", q_slice, re.IGNORECASE))
    return len(re.findall(r"[\[(]\s*\d+(?:\.\d+)?\s*(?:marks?|m)\s*[\])]", q_slice, re.IGNORECASE))


def _detect_shared_marks_from_raw(raw_text: str, q_num: str, mark_val: float) -> bool:
    """True ONLY when raw text for `q_num` shows ONE shared mark covering the whole question block."""
    if not raw_text:
        return False
    q_slice = _extract_question_raw_slice(raw_text, q_num)
    if not q_slice:
        return False
    mark_str = str(int(mark_val)) if mark_val.is_integer() else str(mark_val)
    if q_slice.lstrip().startswith("|"):
        return bool(re.search(rf"\|\s*\*?\*?{re.escape(mark_str)}\*?\*?\s*\|", q_slice))
    return _count_mark_tokens_in_slice(q_slice, mark_val) == 1


def _detect_optional_factor(raw_text: str) -> bool:
    return bool(_CHOICE_RULE_RE.search(raw_text or ""))


def _estimate_paper_attempt_marks(questions: list[PyqQuestionDraft], raw_text: str) -> tuple[float, bool]:
    raw_sum = round(sum(float(q.marks or 0.0) for q in questions), 1)
    return raw_sum, _detect_optional_factor(raw_text)


def merge_duplicate_mark_siblings(
    questions: list[PyqQuestionDraft],
    *,
    raw_text: str = "",
    total_marks: float | None = None,
) -> tuple[list[PyqQuestionDraft], int]:
    """Merges sibling sub-parts ONLY when they genuinely share ONE parent mark or contain orphan fragments."""
    if len(questions) < 2:
        return questions, 0

    raw_sum = sum(float(q.marks or 0.0) for q in questions)
    from app.services.pyq.choice_rules import analyze_paper_marks

    m_info = analyze_paper_marks(questions, total_marks=total_marks, raw_text=raw_text)
    exceeds_total = bool(
        m_info.marks_status == "mismatch"
        and total_marks
        and total_marks > 0
        and raw_sum > total_marks * 1.45
    )

    merged: list[PyqQuestionDraft] = []
    merges_done = 0
    i = 0
    while i < len(questions):
        grp_key = _parent_group_key(questions[i])
        j = i + 1
        while j < len(questions) and _parent_group_key(questions[j]) == grp_key and (questions[j].sub_label or questions[i].sub_label):
            j += 1
        group = questions[i:j]
        if len(group) >= 2:
            distinct_marks = {float(x.marks) for x in group if x.marks is not None}
            has_orphan = any(_looks_like_orphan(x.question_text) for x in group)
            same_single_mark = len(distinct_marks) == 1
            m_val = next(iter(distinct_marks)) if same_single_mark else None

            # NEVER merge independent sub-parts when raw slice shows >= len(group) separate mark tags!
            q_slice = _extract_question_raw_slice(raw_text, grp_key)
            slice_mark_count = _count_mark_tokens_in_slice(q_slice, m_val) if q_slice else 0
            clearly_independent = (
                slice_mark_count >= len(group)
                and not has_orphan
                and not q_slice.lstrip().startswith("|")
            )
            if not clearly_independent:
                parent_single_mark = bool(
                    same_single_mark
                    and m_val is not None
                    and (
                        exceeds_total
                        or _detect_shared_marks_from_raw(raw_text, grp_key, m_val)
                        or has_orphan
                    )
                )
                starts_with_setup = bool(
                    re.search(r"^\s*(?:consider|let|given|suppose)\b", group[0].question_text, re.IGNORECASE)
                    and any(_looks_like_orphan(x.question_text) for x in group[1:])
                )
                if parent_single_mark or starts_with_setup:
                    lines: list[str] = []
                    for idx_g, item in enumerate(group):
                        sub_raw = _normalize_sub_label(item.sub_label) or ""
                        tokens = re.findall(r"\([a-z0-9]+\)", sub_raw)
                        lbl = tokens[-1] if tokens else ""
                        body = clean_question_text(item.question_text)
                        if lbl and not re.match(rf"^(?:\({re.escape(lbl.strip('()'))}\)|{re.escape(lbl.strip('()'))}[).])\s+", body, re.IGNORECASE):
                            lines.append(f"{lbl} {body}" if idx_g > 0 or not re.search(rf"\b{re.escape(lbl.strip('()'))}\)\s", body) else body)
                        else:
                            lines.append(body)
                    first = group[0]
                    parent_qnum = _normalize_q_num(first.question_number)
                    parent_sub_tokens = re.findall(r"\([a-z0-9]+\)", _normalize_sub_label(first.sub_label) or "")
                    kept_sub = parent_sub_tokens[0] if len(parent_sub_tokens) >= 2 else None
                    merged_marks = m_val if same_single_mark else (
                        round(sum(float(x.marks or 0.0) for x in group), 1) if any(x.marks is not None for x in group) else None
                    )
                    merged.append(
                        PyqQuestionDraft(
                            question_number=parent_qnum,
                            sub_label=kept_sub,
                            section=first.section,
                            page_number=first.page_number,
                            question_text="\n\n".join(lines),
                            marks=merged_marks,
                            question_type=first.question_type,
                            difficulty=first.difficulty,
                            cognitive_level=first.cognitive_level,
                            unit_id=first.unit_id,
                            topic_id=first.topic_id,
                            solution_notes=first.solution_notes,
                        )
                    )
                    merges_done += len(group) - 1
                    i = j
                    continue
        merged.extend(group)
        i = j

    return merged, merges_done


def audit_pyq_draft(
    draft: PyqDraftOut,
    *,
    subject_name: str = "",
    topics: list[Any] | None = None,
) -> list[PyqAuditIssue]:
    """Runs deterministic quality checks over a PYQ paper draft and returns actionable issues."""
    issues: list[PyqAuditIssue] = []
    qs = draft.questions

    if not qs:
        issues.append(
            PyqAuditIssue(
                severity="error",
                code="NO_QUESTIONS",
                message="No questions were extracted from this paper. Try 'Refine with AI' or add questions manually.",
            )
        )
        return issues

    if len(qs) <= 2 and len(draft.raw_text or "") > 600:
        issues.append(
            PyqAuditIssue(
                severity="warning",
                code="LOW_QUESTION_COUNT",
                message=f"Only {len(qs)} question(s) extracted from a long paper — some questions may have been skipped.",
            )
        )

    # 1. CO-mark tag count check (ignore handwritten margin notes so e.g. 10 printed + 1 note = 10!)
    clean_raw_for_co = _HANDWRITTEN_NOTE_RE.sub("", draft.raw_text or "")
    co_tags = _CO_MARK_RE.findall(clean_raw_for_co)
    if len(co_tags) >= 3 and len(qs) < len(co_tags):
        issues.append(
            PyqAuditIssue(
                severity="error",
                code="CO_MARK_COUNT_MISMATCH",
                message=(
                    f"Source paper has {len(co_tags)} marked question blocks (`marks(CO...)`), "
                    f"but only {len(qs)} question(s) were extracted — some sub-questions were merged or skipped."
                ),
            )
        )

    # 2. Title/exam_name duplication check
    if draft.exam_name and subject_name and (
        draft.exam_name.strip().lower() == subject_name.strip().lower()
        or draft.title.lower().count(subject_name.strip().lower()) >= 2
    ):
        issues.append(
            PyqAuditIssue(
                severity="warning",
                code="DUPLICATE_EXAM_TITLE",
                message="Paper title repeats the subject name instead of showing the exam type (e.g. Mid Sem / End Sem).",
                auto_fixable=True,
            )
        )

    # 3. Missing exam year
    if not draft.exam_year:
        issues.append(
            PyqAuditIssue(
                severity="warning",
                code="MISSING_EXAM_YEAR",
                message="Exam year is missing — trend charts and repeat year spans work best with a year set.",
            )
        )

    # 4. Sum of marks vs total_marks (choice-aware across all university exam formats!)
    from app.services.pyq.choice_rules import analyze_paper_marks

    marks_info = analyze_paper_marks(qs, total_marks=draft.total_marks, raw_text=draft.raw_text)
    raw_sum = marks_info.printed_marks_sum
    if draft.total_marks and draft.total_marks > 0 and raw_sum > 0:
        if marks_info.marks_status == "mismatch":
            issues.append(
                PyqAuditIssue(
                    severity="error",
                    code="MARKS_EXCEED_PAPER_TOTAL",
                    message=(
                        f"Extracted question marks add up to {raw_sum:g}M, above paper total "
                        f"({draft.total_marks:g}M) with no choice rules detected. Sub-parts may have copied their parent question's marks."
                    ),
                    auto_fixable=True,
                )
            )
        elif marks_info.marks_status == "incomplete":
            issues.append(
                PyqAuditIssue(
                    severity="error" if raw_sum < draft.total_marks * 0.72 else "warning",
                    code="MARKS_BELOW_PAPER_TOTAL",
                    message=(
                        f"Extracted marks only total {raw_sum:g}M out of {draft.total_marks:g}M — "
                        "some questions or sub-parts are missing or merged."
                    ),
                )
            )

    # 5. Sibling sub-parts sharing identical parent marks
    groups: dict[str, list[tuple[int, PyqQuestionDraft]]] = defaultdict(list)
    for idx, q in enumerate(qs):
        if q.sub_label:
            groups[_parent_group_key(q)].append((idx, q))
    for gkey, members in groups.items():
        if len(members) >= 2:
            mvals = [m[1].marks for m in members if m[1].marks is not None]
            if len(mvals) == len(members) and len(set(mvals)) == 1:
                mv = float(mvals[0])
                q_slice = _extract_question_raw_slice(draft.raw_text, gkey)
                if q_slice and _count_mark_tokens_in_slice(q_slice, mv) >= len(members) and not q_slice.lstrip().startswith("|"):
                    continue
                if draft.total_marks and mv * len(members) >= draft.total_marks * 0.35:
                    issues.append(
                        PyqAuditIssue(
                            severity="error",
                            code="DUPLICATE_GROUP_MARKS",
                            message=(
                                f"{gkey} has {len(members)} sub-parts each assigned {mv:g}M "
                                f"({mv * len(members):g}M combined) — looks like a shared parent mark was duplicated."
                            ),
                            question_index=members[0][0],
                            auto_fixable=True,
                        )
                    )
                elif _detect_shared_marks_from_raw(draft.raw_text, gkey, mv):
                    issues.append(
                        PyqAuditIssue(
                            severity="warning",
                            code="DUPLICATE_GROUP_MARKS",
                            message=(
                                f"{gkey} has {len(members)} sub-parts each given {mv:g}M — "
                                "check if the mark belongs to the whole question instead."
                            ),
                            question_index=members[0][0],
                            auto_fixable=True,
                        )
                    )

    # 6. Per-question checks
    seen_keys: dict[tuple[str, str], int] = {}
    seen_texts: dict[str, int] = {}
    unmapped_count = 0
    missing_marks_count = 0
    topic_by_id = {t.id: t for t in (topics or [])}

    for idx, q in enumerate(qs):
        qtext = q.question_text or ""
        lbl = f"{q.question_number}{q.sub_label or ''}"

        if _looks_like_orphan(qtext):
            issues.append(
                PyqAuditIssue(
                    severity="warning",
                    code="ORPHANED_SUBPART",
                    message=f"{lbl} looks like a dangling sub-part missing its parent context (\"{qtext[:60].strip()}\").",
                    question_index=idx,
                    auto_fixable=bool(q.sub_label),
                )
            )

        if (
            r"\*" in qtext
            or "<br" in qtext.lower()
            or "&nbsp;" in qtext.lower()
            or "does not itself display" in qtext.lower()
            or _CO_MARK_RE.search(qtext)
        ):
            issues.append(
                PyqAuditIssue(
                    severity="warning",
                    code="GARBLED_MARKDOWN",
                    message=f"{lbl} contains raw HTML/escaped characters, CO tag, or watermark text.",
                    question_index=idx,
                    auto_fixable=True,
                )
            )

        if _has_unbalanced_math(qtext):
            issues.append(
                PyqAuditIssue(
                    severity="warning",
                    code="UNBALANCED_MATH",
                    message=f"{lbl} has an unclosed `$` or `$$` math delimiter — equations may render oddly.",
                    question_index=idx,
                )
            )

        if topics:
            matches = match_all_syllabus_topics(qtext, topics, max_results=3)
            if matches:
                best_score, best_t = matches[0]
                matched_ids = {m[1].id for m in matches}
                # Only suggest a different topic on a strong full-title match (never a single generic word)
                best_title_plain = _fold_text(best_t.title).replace("-", " ")
                if (
                    q.topic_id
                    and q.topic_id not in matched_ids
                    and best_score >= 6.0
                    and len(best_title_plain.split()) >= 2
                ):
                    cur_name = topic_by_id[q.topic_id].title if q.topic_id in topic_by_id else q.topic_id
                    issues.append(
                        PyqAuditIssue(
                            severity="info",
                            code="TOPIC_MISMATCH",
                            message=f"{lbl} is mapped to '{cur_name}', and also mentions '{best_t.title}'.",
                            question_index=idx,
                            auto_fixable=True,
                        )
                    )

        if q.marks is None:
            missing_marks_count += 1
        if not q.unit_id and not q.topic_id:
            unmapped_count += 1

        dup_key = (_normalize_q_num(q.question_number), _normalize_sub_label(q.sub_label) or "")
        if dup_key in seen_keys:
            issues.append(
                PyqAuditIssue(
                    severity="warning",
                    code="DUPLICATE_QUESTION_ENTRY",
                    message=f"{lbl} appears more than once in this paper (also row #{seen_keys[dup_key] + 1}).",
                    question_index=idx,
                )
            )
        else:
            seen_keys[dup_key] = idx

        nt = _norm_key(qtext)
        if len(nt) >= 18:
            if nt in seen_texts:
                issues.append(
                    PyqAuditIssue(
                        severity="warning",
                        code="DUPLICATE_QUESTION_ENTRY",
                        message=f"{lbl} has identical wording to row #{seen_texts[nt] + 1} in the same paper.",
                        question_index=idx,
                    )
                )
            else:
                seen_texts[nt] = idx

    if missing_marks_count > 0:
        issues.append(
            PyqAuditIssue(
                severity="info",
                code="MISSING_MARKS",
                message=f"{missing_marks_count} question(s) have no marks assigned — fill them in for accurate unit weightage.",
            )
        )
    if unmapped_count > 0:
        issues.append(
            PyqAuditIssue(
                severity="info",
                code="UNMAPPED_SYLLABUS",
                message=f"{unmapped_count}/{len(qs)} question(s) aren't mapped to a syllabus unit/topic yet.",
            )
        )
    return issues


def auto_repair_pyq_draft(
    draft: PyqDraftOut,
    *,
    subject_name: str = "",
    units: list[Any] | None = None,
    topics: list[Any] | None = None,
) -> tuple[PyqDraftOut, dict[str, Any]]:
    """Applies deterministic, zero-token repairs for common PYQ extraction & topic-mapping defects."""
    raw = draft.raw_text or ""
    fixes: list[str] = []

    exam_name = draft.exam_name
    if not exam_name or (subject_name and exam_name.strip().lower() == subject_name.strip().lower()):
        inferred_ex = infer_exam_name(raw, title_hint=draft.title, subject_name=subject_name)
        if inferred_ex:
            exam_name = inferred_ex
            fixes.append(f"Detected exam type '{inferred_ex}'")
        elif subject_name and exam_name and exam_name.strip().lower() == subject_name.strip().lower():
            exam_name = None
            fixes.append("Removed duplicated subject name from exam type")

    exam_year = draft.exam_year or infer_exam_year(raw, title_hint=draft.title)
    if draft.exam_year is None and exam_year is not None:
        fixes.append(f"Detected exam year {exam_year}")

    title = build_clean_paper_title(
        subject_name=subject_name,
        exam_name=exam_name,
        exam_year=exam_year,
        fallback=draft.title,
    )
    if title != draft.title and subject_name:
        fixes.append("Cleaned duplicate paper title")

    cleaned_qs: list[PyqQuestionDraft] = []
    text_clean_count = 0
    topic_fix_count = 0
    for q in draft.questions:
        new_text = clean_question_text(q.question_text)
        if new_text != (q.question_text or "").strip():
            text_clean_count += 1
        if not new_text or len(new_text) < 3:
            continue
        new_uid, new_tid = q.unit_id, q.topic_id
        if topics:
            matches = match_all_syllabus_topics(new_text, topics, max_results=3)
            if matches:
                matched_ids = {m[1].id for m in matches}
                if not new_tid or (new_tid not in matched_ids and matches[0][0] >= 3.2):
                    best_t = matches[0][1]
                    if best_t.id != new_tid:
                        new_tid = best_t.id
                        new_uid = best_t.unit_id
                        topic_fix_count += 1
        cleaned_qs.append(
            q.model_copy(
                update={
                    "question_number": _normalize_q_num(q.question_number),
                    "sub_label": _normalize_sub_label(q.sub_label),
                    "question_text": new_text,
                    "unit_id": new_uid,
                    "topic_id": new_tid,
                }
            )
        )
    if text_clean_count > 0:
        fixes.append(f"Cleaned formatting/CO artifacts in {text_clean_count} question(s)")
    if topic_fix_count > 0:
        fixes.append(f"Corrected syllabus topic mapping on {topic_fix_count} question(s)")

    merged_qs, merges_done = merge_duplicate_mark_siblings(
        cleaned_qs, raw_text=raw, total_marks=draft.total_marks
    )
    if merges_done > 0:
        fixes.append(f"Merged {merges_done} duplicated/orphaned sub-part row(s) back under parent marks")

    repaired = draft.model_copy(
        update={
            "title": title,
            "exam_name": exam_name,
            "exam_year": exam_year,
            "questions": merged_qs,
        }
    )
    repaired.audit_issues = audit_pyq_draft(repaired, subject_name=subject_name, topics=topics)
    return repaired, {"fixes_applied": fixes, "merges_done": merges_done, "topic_fixes": topic_fix_count}
