from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas.rag import RetrievedChunkOut

_MULTI_NL_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_WORD_RE = re.compile(r"[a-z0-9]+")


def _compact_text(raw: str) -> str:
    """Strips redundant blank lines and horizontal padding while keeping Markdown/LaTeX intact."""
    lines = [
        _MULTI_SPACE_RE.sub(" ", line).rstrip()
        if not line.lstrip().startswith(("```", "|"))
        else line.rstrip()
        for line in (raw or "").strip().splitlines()
    ]
    return _MULTI_NL_RE.sub("\n\n", "\n".join(lines)).strip()


def _word_set(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


def _is_near_duplicate(candidate_words: set[str], seen_sets: list[set[str]], threshold: float = 0.78) -> bool:
    if len(candidate_words) < 12:
        return False
    for prev in seen_sets:
        union = len(candidate_words | prev)
        if union and (len(candidate_words & prev) / union) >= threshold:
            return True
    return False


@dataclass
class AssembledContext:
    formatted_context: str
    selected_chunks: list[RetrievedChunkOut]
    total_tokens_estimate: int
    insufficient_context: bool


def assemble_context(
    chunks: list[RetrievedChunkOut],
    *,
    token_budget: int = 2200,
    max_per_document: int | None = None,
    low_confidence: bool = False,
) -> AssembledContext:
    """Packs highest-ranked, non-duplicate chunks within a tight token budget.

    Uses compact source headers (``[1] file p.3 (Section)``), collapses wasted whitespace,
    and skips near-duplicate overlapping chunks without dropping unique proofs or examples.
    """
    if not chunks or low_confidence:
        return AssembledContext(
            formatted_context="",
            selected_chunks=[],
            total_tokens_estimate=0,
            insufficient_context=True,
        )

    distinct_docs = len({c.document_id for c in chunks})
    effective_cap = (
        max_per_document
        if max_per_document is not None
        else (len(chunks) if distinct_docs <= 2 else 3)
    )

    selected: list[RetrievedChunkOut] = []
    compact_bodies: list[str] = []
    seen_word_sets: list[set[str]] = []
    doc_counts: dict[str, int] = {}
    used_tokens = 0

    for chunk in chunks:
        if doc_counts.get(chunk.document_id, 0) >= effective_cap:
            continue
        body = _compact_text(chunk.content)
        if not body:
            continue
        ws = _word_set(body)
        if _is_near_duplicate(ws, seen_word_sets):
            continue
        est = max(1, (len(body) + 3) // 4) + 14
        if selected and used_tokens + est > token_budget:
            continue
        selected.append(chunk)
        compact_bodies.append(body)
        seen_word_sets.append(ws)
        doc_counts[chunk.document_id] = doc_counts.get(chunk.document_id, 0) + 1
        used_tokens += est

    # If cap/dedup trimmed everything, keep top hit
    if not selected and chunks:
        body = _compact_text(chunks[0].content)
        selected = [chunks[0]]
        compact_bodies = [body]
        used_tokens = max(1, (len(body) + 3) // 4) + 14

    blocks: list[str] = []
    for idx, (ch, body) in enumerate(zip(selected, compact_bodies), start=1):
        loc = f" p.{ch.page_number}" if ch.page_number else ""
        sec = f" ({ch.section_title})" if ch.section_title else ""
        header = f"[{idx}] {ch.filename}{loc}{sec}"
        blocks.append(f"{header}\n{body}")

    formatted = "\n\n".join(blocks)
    return AssembledContext(
        formatted_context=formatted,
        selected_chunks=selected,
        total_tokens_estimate=used_tokens,
        insufficient_context=len(selected) == 0,
    )
