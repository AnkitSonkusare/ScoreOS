from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from app.document_processing.chunking.sanitizer import is_meaningful_chunk, sanitize_page_text
from app.document_processing.parsers.base import ParsedPage


@dataclass
class ChunkDraft:
    chunk_index: int
    page_number: int
    section_title: str | None
    chunk_type: str  # text | table | equation | vision
    content: str
    token_estimate: int


def estimate_tokens(text: str) -> int:
    # Balanced word + character estimate for prose, Markdown tables, and LaTeX
    word_count = len(re.findall(r"\S+", text or ""))
    char_est = (len(text or "") + 3) // 4
    return max(1, int((word_count * 1.3 + char_est) / 2))


def _fingerprint(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").lower()).strip()
    return hashlib.sha256(norm.encode("utf-8", errors="ignore")).hexdigest()[:24]


def _detect_chunk_type(text: str, page_method: str) -> str:
    stripped = text.strip()
    if stripped.startswith("|") and "\n| ---" in stripped:
        return "table"
    if "$$" in stripped or "\\begin{" in stripped or len(re.findall(r"[=∑∫√≤≥≠≈∂∇]", stripped)) >= 4:
        return "equation"
    if page_method == "vision":
        return "vision"
    return "text"


def _extract_heading(line: str) -> str | None:
    s = line.strip()
    if s.startswith("#"):
        return s.lstrip("#").strip()[:200] or None
    if re.match(r"^(Unit|Chapter|Section|Lecture|Topic|Module|Question|Q\.?)\s*\d*[:.\-\s]", s, re.IGNORECASE) and len(s) <= 120:
        return s
    return None


def _split_atomic_blocks(raw_text: str) -> list[str]:
    """Splits page text into paragraphs while keeping ``$$...$$``, ``\\begin...\\end``, and tables intact."""
    blocks: list[str] = []
    cur: list[str] = []
    in_code = False
    in_display_math = False
    latex_env_depth = 0

    for line in raw_text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            cur.append(line)
            continue
        if in_code:
            cur.append(line)
            continue

        if stripped.count("$$") % 2 == 1:
            in_display_math = not in_display_math
        latex_env_depth += len(re.findall(r"\\begin\{", stripped))
        latex_env_depth = max(0, latex_env_depth - len(re.findall(r"\\end\{", stripped)))

        if not stripped and not in_display_math and latex_env_depth == 0:
            if cur:
                blk = "\n".join(cur).strip()
                if blk:
                    blocks.append(blk)
                cur = []
        else:
            cur.append(line)

    if cur:
        blk = "\n".join(cur).strip()
        if blk:
            blocks.append(blk)
    return blocks


def _split_oversized_block(block: str, target_chars: int, overlap_chars: int) -> list[str]:
    if len(block) <= target_chars:
        return [block]
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\\$#])", block)
    if len(sentences) == 1:
        # Word-safe slicing so we never cut tokens or words in half
        words = block.split()
        if len(words) <= 2:
            return [block[:target_chars].strip()]
        parts: list[str] = []
        cur: list[str] = []
        cur_len = 0
        for w in words:
            wlen = len(w) + (1 if cur else 0)
            if cur and cur_len + wlen > target_chars:
                parts.append(" ".join(cur))
                # Word-level overlap
                overlap_words: list[str] = []
                olen = 0
                for prev in reversed(cur):
                    if olen + len(prev) + 1 > overlap_chars:
                        break
                    overlap_words.insert(0, prev)
                    olen += len(prev) + 1
                cur = overlap_words + [w]
                cur_len = sum(len(x) for x in cur) + max(0, len(cur) - 1)
            else:
                cur.append(w)
                cur_len += wlen
        if cur:
            parts.append(" ".join(cur))
        return [p for p in parts if p]

    parts = []
    current = ""
    for sentence in sentences:
        if not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= target_chars:
            current = f"{current} {sentence}"
        else:
            parts.append(current.strip())
            tail = current[-overlap_chars:].strip() if overlap_chars > 0 else ""
            # Trim partial leading word from overlap tail
            if tail and " " in tail:
                tail = tail.split(" ", 1)[1].strip()
            current = f"{tail} {sentence}".strip() if tail and len(tail) + len(sentence) < target_chars else sentence
    if current.strip():
        parts.append(current.strip())
    return parts


def chunk_pages(
    pages: list[ParsedPage],
    *,
    target_chars: int = 1600,
    overlap_chars: int = 200,
    min_chars: int = 30,
) -> list[ChunkDraft]:
    """Produces sanitized, deduplicated, LaTeX-safe, page-anchored semantic chunks."""
    drafts: list[ChunkDraft] = []
    seen_fps: set[str] = set()
    chunk_index = 0
    rolling_section: str | None = None
    prev_page_tail: str = ""

    def emit_chunk(page_num: int, section: str | None, ctype: str, content: str, *, allow_short: bool = False) -> None:
        nonlocal chunk_index
        cleaned = sanitize_page_text(content)
        if not cleaned:
            return
        if not allow_short and not is_meaningful_chunk(cleaned, min_chars=min_chars):
            return
        if allow_short and not is_meaningful_chunk(cleaned, min_chars=12):
            return
        fp = _fingerprint(cleaned)
        if fp in seen_fps:
            return
        seen_fps.add(fp)
        drafts.append(
            ChunkDraft(
                chunk_index=chunk_index,
                page_number=page_num,
                section_title=section,
                chunk_type=ctype,
                content=cleaned,
                token_estimate=estimate_tokens(cleaned),
            )
        )
        chunk_index += 1

    for page in pages:
        raw_text = sanitize_page_text(page.text_content or "")
        # Persist cleaned page text back onto the ParsedPage so Library Inspector & word_count stay spotless!
        page.text_content = raw_text
        if not raw_text:
            continue

        if page.section_title:
            rolling_section = page.section_title

        paragraphs = _split_atomic_blocks(raw_text)
        if not paragraphs:
            continue

        buffer: list[str] = []
        buffer_len = 0
        current_section = rolling_section

        first_para_heading = _extract_heading(paragraphs[0].splitlines()[0]) if paragraphs else None
        if prev_page_tail and not first_para_heading and overlap_chars > 0:
            carry = prev_page_tail[-min(overlap_chars, 180):].strip()
            if carry and is_meaningful_chunk(carry, min_chars=16):
                buffer.append(f"…{carry}")
                buffer_len = len(carry) + 1

        def flush_buffer() -> None:
            nonlocal buffer, buffer_len
            if not buffer:
                return
            combined = "\n\n".join(buffer).strip()
            emit_chunk(
                page.page_number,
                current_section,
                _detect_chunk_type(combined, page.extraction_method),
                combined,
                allow_short=(len(drafts) == 0),
            )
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
                flush_buffer()
                for part in _split_oversized_block(para, max(target_chars, 2600), 120):
                    emit_chunk(page.page_number, current_section, "table", part, allow_short=True)
                continue

            if len(para) > target_chars:
                flush_buffer()
                for part in _split_oversized_block(para, target_chars, overlap_chars):
                    emit_chunk(
                        page.page_number,
                        current_section,
                        _detect_chunk_type(part, page.extraction_method),
                        part,
                    )
                continue

            if buffer_len + len(para) + 2 > target_chars and buffer:
                last_para = buffer[-1]
                flush_buffer()
                if overlap_chars > 0 and len(last_para) <= overlap_chars and is_meaningful_chunk(last_para, min_chars=16):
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
