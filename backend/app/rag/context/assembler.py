from __future__ import annotations

from dataclasses import dataclass

from app.schemas.rag import RetrievedChunkOut


@dataclass
class AssembledContext:
    formatted_context: str
    selected_chunks: list[RetrievedChunkOut]
    total_tokens_estimate: int
    insufficient_context: bool


def assemble_context(
    chunks: list[RetrievedChunkOut],
    *,
    token_budget: int = 3800,
    max_per_document: int | None = None,
    low_confidence: bool = False,
) -> AssembledContext:
    """Packs highest-ranked chunks within the token budget with adaptive source diversity.

    When only 1–2 documents exist in the retrieved candidates (e.g. studying a single PDF),
    we avoid artificially dropping the best proofs/examples via a hard diversity cap.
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
    doc_counts: dict[str, int] = {}
    used_tokens = 0

    for chunk in chunks:
        if doc_counts.get(chunk.document_id, 0) >= effective_cap:
            continue
        est = max(1, (len(chunk.content) + 3) // 4) + 35
        if selected and used_tokens + est > token_budget:
            continue
        selected.append(chunk)
        doc_counts[chunk.document_id] = doc_counts.get(chunk.document_id, 0) + 1
        used_tokens += est

    # If diversity cap trimmed everything, keep top hit
    if not selected and chunks:
        selected = [chunks[0]]
        used_tokens = max(1, (len(chunks[0].content) + 3) // 4)

    blocks: list[str] = []
    for idx, ch in enumerate(selected, start=1):
        meta_parts = [f"Source [{idx}]", f"File: {ch.filename}"]
        if ch.subject_name:
            meta_parts.append(f"Subject: {ch.subject_name}")
        if ch.page_number:
            meta_parts.append(f"Page/Slide: {ch.page_number}")
        if ch.section_title:
            meta_parts.append(f"Section: {ch.section_title}")
        header = " | ".join(meta_parts)
        blocks.append(f"{header}\n\"\"\"\n{ch.content.strip()}\n\"\"\"")

    formatted = "\n\n---\n\n".join(blocks)
    return AssembledContext(
        formatted_context=formatted,
        selected_chunks=selected,
        total_tokens_estimate=used_tokens,
        insufficient_context=len(selected) == 0,
    )
