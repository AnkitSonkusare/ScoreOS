"""Modular 9-engine PYQ Exam Intelligence package.

Deterministic engines (0 LLM calls required):
  1. extractor.py    — Extraction verification metadata, field confidence & paper completeness
  2. mapper.py       — Multi-topic & subtopic syllabus mapping with manual lock & history
  3. dedup.py        — Pure cross-paper duplicate detection with pairwise similarity scores
  4. analytics.py    — Frequency analytics & 3-way syllabus coverage (syllabus vs PYQs vs resources)
  5. evolution.py    — Question evolution timelines & question setter pattern intelligence
  6. trends.py       — Year-wise trajectories, marks shifts, type shifts & matrices
  7. performance.py  — Expanded student performance, mistake memory & mastery scoring
  8. strategy.py     — 3-part prediction (historical, trend, personal priority) & study plan

Read-only LLM layer (strictly isolated from calculations):
  9. intelligence.py — Evidence-backed explanations citing verified snapshot IDs + claim guard
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

ANALYTICS_VERSION = 2


def compute_data_hash(payload: dict[str, Any]) -> str:
    """Deterministic SHA-256 fingerprint for analytics snapshots & LLM insight caching."""
    encoded = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:32]


def classify_data_sufficiency(papers_count: int) -> tuple[str, str]:
    """Honest data-sufficiency gate — never invent trend confidence on tiny samples."""
    if papers_count <= 1:
        return (
            "insufficient_data",
            f"Only {papers_count} paper available — trend claims and probability estimates require at least 2–3 papers.",
        )
    if papers_count == 2:
        return (
            "limited",
            "Based on 2 papers — directional patterns are tentative; add 1–3 more papers for stronger confidence.",
        )
    if papers_count <= 4:
        return (
            "moderate",
            f"Based on {papers_count} papers — useful recurring patterns, moderate historical confidence.",
        )
    return (
        "strong",
        f"Based on {papers_count} papers — solid historical evidence across multiple exams.",
    )
