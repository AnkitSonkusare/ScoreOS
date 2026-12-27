from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.orm import Session


FTS_TABLE_NAME = "document_chunks_fts"


def ensure_fts_table(db: Session) -> None:
    """Creates the SQLite FTS5 virtual table if it does not already exist."""
    db.execute(
        text(
            f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE_NAME} USING fts5(
                chunk_id UNINDEXED,
                document_id UNINDEXED,
                subject_id UNINDEXED,
                content,
                section_title,
                filename,
                tokenize = 'porter unicode61'
            )
            """
        )
    )
    db.commit()


# Common English + Hinglish academic filler words that drown out BM25 precision in OR queries
_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "in", "on", "at", "of", "to", "for", "with", "by", "from", "as", "into",
    "that", "this", "these", "those", "it", "its", "or", "and", "but", "if",
    "not", "no", "can", "could", "would", "should", "will", "do", "does", "did",
    "what", "which", "who", "whom", "whose", "where", "when", "why", "how",
    "tell", "me", "give", "show", "explain", "define", "describe", "please",
    "my", "your", "our", "their", "about", "notes", "pdf", "document", "docs",
    "page", "topic", "subject", "difference", "between", "using", "based",
    "most", "important", "best", "some", "any", "all", "everything", "something",
    "start", "begin", "continue", "next", "more", "less", "again", "try", "retry",
    "remaining", "left", "part", "one", "two", "go", "teach", "learn", "study",
    "numerical", "numericals", "problem", "problems", "question", "questions",
    "revision", "revise", "summary", "summarize", "overview", "brief", "quick",
    "exam", "marks", "mark", "module", "unit", "chapter", "hi", "hello", "hey",
    "ok", "okay", "yes", "sure", "pls",
    "kya", "hai", "hain", "ko", "ka", "ki", "ke", "se", "mein", "aur", "bhi",
    "batao", "samjhao", "mujhe", "mera", "mere", "meri", "ye", "wo", "iska",
    "uska", "ek", "koi", "kaise", "kyu", "kyun", "par", "pe", "dobara", "phir",
}

_MATH_SYMBOL_WORDS: tuple[tuple[str, str], ...] = (
    ("∪", " union "),
    ("∩", " intersection "),
    ("×", " cartesian product "),
    ("∑", " summation sigma "),
    ("∫", " integral "),
    ("⇒", " implies "),
    ("⇔", " iff equivalent "),
    ("≤", " leq less equal "),
    ("≥", " geq greater equal "),
    ("≠", " neq not equal "),
    ("≈", " approx "),
    ("√", " sqrt root "),
    ("∂", " partial derivative "),
    ("∇", " gradient nabla "),
    ("∞", " infinity "),
    ("∈", " element of "),
    ("⊆", " subset "),
    ("∀", " forall "),
    ("∃", " exists "),
)


def _normalize_query_text(raw_query: str) -> str:
    s = raw_query.strip()
    for sym, word in _MATH_SYMBOL_WORDS:
        if sym in s:
            s = s.replace(sym, word)
    # Strip LaTeX command backslashes cleanly while preserving names (e.g. \Rightarrow -> Rightarrow)
    s = re.sub(r"\\([A-Za-z]+)", r" \1 ", s)
    return s


def extract_query_terms(raw_query: str) -> list[str]:
    """Extracts meaningful, deduplicated search terms with stopwords removed."""
    normalized = _normalize_query_text(raw_query)
    if not normalized:
        return []
    raw_tokens = re.findall(r"[\w]+", normalized, flags=re.UNICODE)
    filtered = [t for t in raw_tokens if t.lower() not in _STOPWORDS and (len(t) >= 2 or t.isdigit())]
    # Fall back to raw tokens if query consisted exclusively of stopwords / single chars
    source = filtered if filtered else raw_tokens
    seen: set[str] = set()
    terms: list[str] = []
    for tok in source:
        low = tok.lower()
        if low in seen:
            continue
        seen.add(low)
        terms.append(tok)
        if len(terms) >= 16:
            break
    return terms


def _quote_fts_term(token: str) -> str:
    escaped = token.replace('"', '""')
    return f'"{escaped}"*' if len(escaped) >= 3 else f'"{escaped}"'


def build_fts_queries(raw_query: str) -> tuple[str, str]:
    """Returns ``(strict_and_query, relaxed_or_query)`` for two-tier FTS5 recall."""
    terms = extract_query_terms(raw_query)
    if not terms:
        return "", ""
    quoted = [_quote_fts_term(t) for t in terms]
    strict_q = " AND ".join(quoted) if len(quoted) <= 6 else " AND ".join(quoted[:5])
    relaxed_q = " OR ".join(quoted)
    return strict_q, relaxed_q


def sanitize_fts_query(raw_query: str) -> str:
    """Converts free-form student input into a safe FTS5 query string (stopword-filtered)."""
    _, relaxed_q = build_fts_queries(raw_query)
    return relaxed_q


def delete_document_fts(db: Session, document_id: str) -> None:
    db.execute(
        text(f"DELETE FROM {FTS_TABLE_NAME} WHERE document_id = :doc_id"),
        {"doc_id": document_id},
    )


def insert_chunk_fts_rows(db: Session, rows: list[dict[str, str | None]]) -> None:
    if not rows:
        return
    db.execute(
        text(
            f"""
            INSERT INTO {FTS_TABLE_NAME} (chunk_id, document_id, subject_id, content, section_title, filename)
            VALUES (:chunk_id, :document_id, :subject_id, :content, :section_title, :filename)
            """
        ),
        rows,
    )


def rebuild_fts_index(db: Session) -> int:
    ensure_fts_table(db)
    db.execute(text(f"DELETE FROM {FTS_TABLE_NAME}"))
    result = db.execute(
        text(
            """
            INSERT INTO document_chunks_fts (chunk_id, document_id, subject_id, content, section_title, filename)
            SELECT c.id, c.document_id, COALESCE(c.subject_id, ''), c.content, COALESCE(c.section_title, ''), d.original_filename
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            """
        )
    )
    db.commit()
    return int(result.rowcount or 0)
