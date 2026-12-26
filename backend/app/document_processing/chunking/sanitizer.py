"""Text hygiene & repetition-loop sanitizer for Vision/PDF/Office extracted pages.

Prevents HTML entity spam (e.g. repeated ``&nbsp;`` alignment loops), degenerate LLM
repetition tails, and pure-punctuation noise from creating junk chunks or wasting embeddings.
"""
from __future__ import annotations

import re

_NBSP_ENTITY_RE = re.compile(r"(?:&nbsp;|&#0*160;|&#x0*a0;|\u00a0)+", re.IGNORECASE)
_BROKEN_NBSP_RE = re.compile(r"(?:\b(?:sp|bsp|nbsp);)+", re.IGNORECASE)
_MULTI_SPACE_RE = re.compile(r"[ \t]{3,}")
# Catch any 2–16 char non-border unit repeated >= 12 times consecutively (ignore table --- / === / ...)
_REPEAT_UNIT_RE = re.compile(r"((?:(?![\-=_.*#])[A-Za-z0-9&;/\\:.,()\[\]{}]){2,16}?)\1{11,}")


def has_live_repetition_loop(text: str) -> bool:
    """Fast check run inside SSE streaming to abort degenerate loops early."""
    if not text or len(text) < 120:
        return False
    tail = text[-600:]
    # Explicit &nbsp; spam (>= 15 occurrences in the last 600 chars)
    if len(_NBSP_ENTITY_RE.findall(tail)) >= 8 or tail.lower().count("&nbsp;") >= 15:
        return True
    # Any repeated 2–16 char unit >= 12 times consecutively at the tail
    if _REPEAT_UNIT_RE.search(tail):
        return True
    # Same non-empty line repeated >= 6 times near the end
    lines = [ln.strip() for ln in tail.splitlines() if len(ln.strip()) >= 8]
    if len(lines) >= 6 and len(set(lines[-6:])) == 1:
        return True
    return False


def _sanitize_prose_segment(seg: str) -> str:
    s = seg.replace("\r\n", "\n").replace("\r", "\n")
    # 1. Strip &nbsp; / non-breaking space runs cleanly into single space
    s = _NBSP_ENTITY_RE.sub(" ", s)
    # 2. Remove broken fragments like "sp;&nbsp;" left over after truncation
    s = _BROKEN_NBSP_RE.sub(" ", s)
    # 3. Collapse any degenerate repeated 2–16 char unit (leaving Markdown rules ---/=== intact)
    s = _REPEAT_UNIT_RE.sub(r"\1", s)
    # 4. Clean horizontal whitespace runs per line (preserve Markdown table pipes)
    cleaned_lines: list[str] = []
    prev_line: str | None = None
    repeat_count = 0
    for raw_line in s.split("\n"):
        line = _MULTI_SPACE_RE.sub(" ", raw_line).strip()
        # Drop pure trailing HTML entity fragments
        if re.fullmatch(r"(?:&[a-z]{2,8};?|sp;|bsp;)+", line, re.IGNORECASE):
            continue
        # Collapse >= 3 identical consecutive lines down to 1
        if line and line == prev_line and len(line) >= 4:
            repeat_count += 1
            if repeat_count >= 2:
                continue
        else:
            prev_line = line
            repeat_count = 0
        cleaned_lines.append(line)
    out = "\n".join(cleaned_lines)
    # 5. Collapse excessive blank lines
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def sanitize_page_text(raw: str) -> str:
    """Cleans Vision/extracted page Markdown while preserving fenced code blocks intact."""
    if not raw:
        return ""
    parts = re.split(r"(```[\s\S]*?```)", raw)
    cleaned: list[str] = []
    for part in parts:
        if part.startswith("```"):
            cleaned.append(part)
        else:
            cleaned.append(_sanitize_prose_segment(part))
    joined = "\n".join(p for p in cleaned if p)
    return re.sub(r"\n{3,}", "\n\n", joined).strip()


def is_meaningful_chunk(text: str, min_chars: int = 24) -> bool:
    """Rejects pure whitespace, punctuation, HTML entity remnants, or repeated-word junk."""
    s = (text or "").strip()
    if len(s) < min_chars:
        return False
    # Allow compact valid tables or display equations
    has_math_or_table = ("$$" in s) or ("\\begin{" in s) or (s.startswith("|") and "---" in s)
    words = re.findall(r"[A-Za-z0-9\u0900-\u097F]+", s)
    if not has_math_or_table and len(words) < 3:
        return False
    if len(words) >= 8:
        uniq_ratio = len({w.lower() for w in words}) / len(words)
        if uniq_ratio < 0.12:
            return False
    alnum_chars = sum(1 for c in s if c.isalnum())
    if not has_math_or_table and alnum_chars < max(10, len(s) // 10):
        return False
    return True


def count_clean_words(text: str) -> int:
    """Counts real readable words after sanitizing HTML entity spam."""
    cleaned = sanitize_page_text(text)
    return len(re.findall(r"[A-Za-z0-9\u0900-\u097F$]+", cleaned))
