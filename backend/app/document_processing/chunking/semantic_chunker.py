from __future__ import annotations

import re
from dataclasses import dataclass

from app.document_processing.parsers.base import ParsedPage


@dataclass
class ChunkDraft:
    chunk_index: int
    page_number: int
    section_title: str | None
    chunk_type: str  # text | table | equation | ocr
    content: str
    token_estimate: int


def estimate_tokens(text: str) -> int:
    # Conservative approximation suitable across English, Markdown, and math notation
    return max(1, (len(text) + 3) // 4)


def _detect_chunk_type(text: str, page_method: str) -> str:
    if page_method in ("ocr", "image_ocr", "vision", "vision_ocr"):
        stripped = text.strip()
        if "$$" in stripped or "\\begin{" in stripped or len(re.findall(r"[=∑∫√≤≥≠≈∂∇]", stripped)) >= 4:
            return "equation"
        if stripped.startswith("|") and "\n| ---" in stripped:
            return "table"
        return "ocr" if page_method in ("ocr", "image_ocr") else "vision"
    stripped = text.strip()
    if stripped.startswith("|") and "\n| ---" in stripped:
        return "table"
    if "$$" in stripped or "\\begin{" in stripped or len(re.findall(r"[=∑∫√≤≥≠≈∂∇]", stripped)) >= 4:
        return "equation"
    return "text"


def _extract_heading(line: str) -> str | None:
    s = line.strip()
    if s.startswith("#"):
        return s.lstrip("#").strip()[:200] or None
    if re.match(r"^(Unit|Chapter|Section|Lecture|Topic)\s+\d+[:.\-\s]", s, re.IGNORECASE) and len(s) <= 120:
        return s
    return None


def _split_oversized_block(block: str, target_chars: int, overlap_chars: int) -> list[str]:
    if len(block) <= target_chars:
        return [block]
    # Prefer sentence boundaries when splitting long paragraphs
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\\$#])", block)
    if len(sentences) == 1:
        # Fallback to character window
        chunks: list[str] = []
        start = 0
        step = max(200, target_chars - overlap_chars)
        while start < len(block):
            end = min(len(block), start + target_chars)
            chunks.append(block[start:end].strip())
            if end >= len(block):
                break
            start += step
        return [c for c in chunks if c]

    parts: list[str] = []
    current = ""
    for sentence in sentences:
        if not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= target_chars:
            current = f"{current} {sentence}"
        else:
            parts.append(current.strip())
            # Overlap trailing fragment for continuity
            tail = current[-overlap_chars:].strip() if overlap_chars > 0 else ""
            current = f"{tail} {sentence}".strip() if tail and len(tail) + len(sentence) < target_chars else sentence
    if current.strip():
        parts.append(current.strip())
    return parts


def chunk_pages(
    pages: list[ParsedPage],
    *,
    target_chars: int = 1800,
    overlap_chars: int = 240,
    min_chars: int = 40,
) -> list[ChunkDraft]:
    """Produces page-anchored semantic chunks without merging away citation accuracy."""
    drafts: list[ChunkDraft] = []
    chunk_index = 0
    rolling_section: str | None = None
    prev_page_tail: str = ""

    for page in pages:
        raw_text = (page.text_content or "").strip()
        if not raw_text:
            continue

        if page.section_title:
            rolling_section = page.section_title

        paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", raw_text) if p.strip()]
        buffer: list[str] = []
        buffer_len = 0
        current_section = rolling_section

        # Cross-page continuity: if the previous page ended mid-sentence (no terminal punctuation)
        # and this page doesn't open with a fresh heading, prepend a compact carryover line
        first_para_heading = _extract_heading(paragraphs[0].splitlines()[0]) if paragraphs else None
        if prev_page_tail and not first_para_heading and overlap_chars > 0:
            carry = prev_page_tail[-min(overlap_chars, 200):].strip()
            if carry:
                buffer.append(f"…{carry}")
                buffer_len = len(carry) + 1

        def flush_buffer() -> None:
            nonlocal chunk_index, buffer, buffer_len
            if not buffer:
                return
            combined = "\n\n".join(buffer).strip()
            if len(combined) >= min_chars or (len(combined) > 0 and not drafts):
                drafts.append(
                    ChunkDraft(
                        chunk_index=chunk_index,
                        page_number=page.page_number,
                        section_title=current_section,
                        chunk_type=_detect_chunk_type(combined, page.extraction_method),
                        content=combined,
                        token_estimate=estimate_tokens(combined),
                    )
                )
                chunk_index += 1
            buffer = []
            buffer_len = 0

        for para in paragraphs:
            heading = _extract_heading(para.splitlines()[0])
            if heading:
                if buffer_len > target_chars // 2:
                    flush_buffer()
                current_section = heading
                rolling_section = heading

            is_table = para.startswith("|") and "\n| ---" in para
            if is_table:
                # Keep tables intact as dedicated chunks whenever reasonable
                flush_buffer()
                for part in _split_oversized_block(para, max(target_chars, 2600), 120):
                    drafts.append(
                        ChunkDraft(
                            chunk_index=chunk_index,
                            page_number=page.page_number,
                            section_title=current_section,
                            chunk_type="table",
                            content=part,
                            token_estimate=estimate_tokens(part),
                        )
                    )
                    chunk_index += 1
                continue

            if len(para) > target_chars:
                flush_buffer()
                for part in _split_oversized_block(para, target_chars, overlap_chars):
                    drafts.append(
                        ChunkDraft(
                            chunk_index=chunk_index,
                            page_number=page.page_number,
                            section_title=current_section,
                            chunk_type=_detect_chunk_type(part, page.extraction_method),
                            content=part,
                            token_estimate=estimate_tokens(part),
                        )
                    )
                    chunk_index += 1
                continue

            if buffer_len + len(para) + 2 > target_chars and buffer:
                # Retain trailing overlap paragraph if compact
                last_para = buffer[-1]
                flush_buffer()
                if overlap_chars > 0 and len(last_para) <= overlap_chars:
                    buffer.append(last_para)
                    buffer_len = len(last_para)

            buffer.append(para)
            buffer_len += len(para) + 2

        flush_buffer()
        trimmed_page = raw_text.rstrip()
        if trimmed_page and trimmed_page[-1] not in ".!?:":
            prev_page_tail = trimmed_page.splitlines()[-1].strip()
        else:
            prev_page_tail = ""

    return drafts
