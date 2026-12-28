"""Read-only LLM Exam Intelligence layer with strict numeric claim verification & caching.

Rules:
- NEVER computes statistics or invents probabilities; receives ONLY the compact deterministic snapshot.
- Keyed by `(subject_id, data_hash)` inside `pyq_insights_cache`.
- When no Chat LLM is configured (or the LLM call fails), returns a crisp deterministic offline brief.
- Extracts every numeric claim from LLM prose and flags any number absent from the input snapshot!
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from sqlalchemy.orm import Session

from app.ai.providers.openai_compat import complete_chat_text
from app.core.exceptions import NotFoundError
from app.core.secrets import SecretStore
from app.database.base import utc_now
from app.models.academic import Subject
from app.models.pyq import PyqInsightsCache
from app.schemas.pyq_intelligence import (
    PyqExamIntelligenceOut,
    PyqInsightCard,
    PyqIntelligenceOverviewOut,
)
from app.services.pyq.strategy import build_intelligence_overview
from app.services.pyq_parser_service import _parse_ai_json_response
from app.services.chat_service import get_active_chat_provider, get_fallback_provider
from app.services.usage_stats_service import estimate_tokens, record_usage_event

logger = logging.getLogger(__name__)

_NUM_TOKEN_RE = re.compile(r"\b(\d+(?:\.\d+)?)(%?)(?!\w)")


def _collect_snapshot_numbers(obj: Any, out: set[str]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, int):
        out.add(str(obj))
        return
    if isinstance(obj, float):
        out.add(f"{obj:g}")
        out.add(f"{round(obj, 1):g}")
        out.add(str(int(round(obj))))
        return
    if isinstance(obj, str):
        for num, _pct in _NUM_TOKEN_RE.findall(obj):
            out.add(num)
            try:
                f = float(num)
                out.add(f"{f:g}")
                if f.is_integer():
                    out.add(str(int(f)))
            except ValueError:
                pass
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_snapshot_numbers(v, out)
        return
    if isinstance(obj, (list, tuple, set)):
        for v in obj:
            _collect_snapshot_numbers(v, out)


def verify_numeric_claims(text: str, snapshot: dict[str, Any]) -> tuple[bool, list[str]]:
    """Checks that numeric claims cited in LLM output actually exist in the deterministic snapshot."""
    allowed: set[str] = set()
    _collect_snapshot_numbers(snapshot, allowed)
    unverified: list[str] = []
    seen: set[str] = set()
    # Allow small structural ordinals ("1st", "5 questions") ONLY when not percentages
    trivial_plain = {"0", "1", "2", "3", "4", "5"}
    for num, pct in _NUM_TOKEN_RE.findall(text or ""):
        token = f"{num}{pct}"
        norm = f"{float(num):g}" if "." in num else num
        if not pct and norm in trivial_plain:
            continue
        if num in allowed or norm in allowed:
            continue
        if token not in seen:
            seen.add(token)
            unverified.append(token)
    return (len(unverified) == 0), unverified


def _build_snapshot_for_llm(overview: PyqIntelligenceOverviewOut, subject_name: str) -> dict[str, Any]:
    sp = overview.trends.setter_patterns
    return {
        "subject": subject_name,
        "data_sufficiency": overview.strategy.data_sufficiency,
        "sufficiency_note": overview.strategy.sufficiency_note,
        "papers_count": overview.papers_count,
        "verified_papers_count": overview.verified_papers_count,
        "questions_count": overview.questions_count,
        "verified_questions_count": overview.verified_questions_count,
        "needs_review_count": overview.needs_review_count,
        "duplicate_pairs_count": overview.duplicate_pairs_count,
        "coverage_summary": overview.coverage_summary,
        "theory_pct": sp.theory_pct,
        "numerical_applied_pct": sp.numerical_applied_pct,
        "top_command_words": sp.command_words[:6],
        "marks_buckets": [b.model_dump() for b in overview.marks_buckets],
        "duplicates": [
            {
                "match_type": d.match_type,
                "combined_score_pct": round(d.combined_score * 100),
                "ref_a": f"{d.question_a.paper_label} · {d.question_a.question_number}",
                "ref_b": f"{d.question_b.paper_label} · {d.question_b.question_number}",
                "shared_terms": d.shared_terms[:5],
            }
            for d in overview.duplicates[:8]
        ],
        "evolution_highlights": [
            {
                "topic": c.topic_title,
                "pattern": c.pattern_kind,
                "summary": c.summary,
                "distinct_papers": c.distinct_papers,
                "refs": [f"{s.paper_label} · {s.question_number}" for s in c.steps[:4]],
            }
            for c in overview.trends.evolution_chains[:6]
        ],
        "top_priorities": [
            {
                "topic": i.topic_title,
                "unit": i.unit_label,
                "priority": i.preparation_priority,
                "historical": i.historical_label,
                "trend": i.trend_estimate,
                "in_resources": i.in_resources,
                "is_untested_syllabus": i.is_untested_syllabus,
                "mastery_pct": i.mastery_pct,
                "dominant_mistake": i.dominant_mistake,
                "action": i.recommended_action,
            }
            for i in overview.strategy.items[:12]
        ],
        "performance": {
            "total_attempts": overview.performance.total_attempts,
            "avg_score_pct": overview.performance.avg_score_pct,
            "insights": overview.performance.personalized_insights[:4],
        },
    }


def _build_offline_brief(
    overview: PyqIntelligenceOverviewOut, subject_name: str
) -> tuple[str, dict[str, str], list[PyqInsightCard]]:
    sp = overview.trends.setter_patterns
    cov = overview.coverage_summary
    high_prios = [i for i in overview.strategy.items if i.preparation_priority == "High"]
    missing_res = cov.get("tested_missing_resources", 0)
    untested = sum(1 for i in overview.strategy.items if i.is_untested_syllabus)

    asked = (
        f"Analyzed {overview.papers_count} paper(s) and {overview.questions_count} question(s) "
        f"({overview.duplicate_pairs_count} cross-paper duplicate pair(s))."
    )
    if overview.duplicates:
        d0 = overview.duplicates[0]
        asked += (
            f" Strongest repeat: {d0.question_a.paper_label} {d0.question_a.question_number} "
            f"↔ {d0.question_b.paper_label} {d0.question_b.question_number}."
        )

    if overview.papers_count < 2:
        how_asked = overview.strategy.sufficiency_note
    else:
        cmd_str = ", ".join(f"{c['word']} ({c['count']})" for c in sp.command_words[:3]) or "mixed verbs"
        how_asked = (
            f"Theory vs applied/numerical balance: {sp.theory_pct:g}% vs {sp.numerical_applied_pct:g}%. "
            f"Top command words: {cmd_str}. "
            f"Detected {len(overview.trends.evolution_chains)} question evolution chain(s)."
        )

    prepare = (
        f"Syllabus coverage: {cov.get('in_pyq', 0)}/{cov.get('syllabus_topics', 0)} topics seen in PYQs, "
        f"{cov.get('in_resources', 0)} covered in uploaded study resources, "
        f"{missing_res} tested topic(s) missing notes, and {untested} untested syllabus topic(s)."
    )

    if overview.performance.total_attempts == 0:
        weak = "No practice attempts logged yet. Open any question → Practice to track marks, timing, and mistakes."
    else:
        weak = (
            f"Logged {overview.performance.total_attempts} attempt(s)"
            + (f" at {overview.performance.avg_score_pct:g}% average score." if overview.performance.avg_score_pct is not None else ".")
        )
        if overview.performance.personalized_insights:
            weak += " " + overview.performance.personalized_insights[0]

    if high_prios:
        top_names = ", ".join(i.topic_title for i in high_prios[:3])
        nxt = f"Start with High priority topics: {top_names}."
    elif overview.strategy.items:
        nxt = f"Begin with {overview.strategy.items[0].topic_title}: {overview.strategy.items[0].recommended_action}"
    else:
        nxt = "Import syllabus units and past papers to unlock a prioritized study plan."

    cards: list[PyqInsightCard] = [
        PyqInsightCard(title="What has been asked", detail=asked, cited_refs=[], category="asked"),
        PyqInsightCard(
            title="How the examiner asks",
            detail=how_asked,
            cited_refs=[
                f"{c.steps[0].paper_label} · {c.steps[0].question_number}"
                for c in overview.trends.evolution_chains[:2]
                if c.steps
            ],
            category="pattern",
        ),
        PyqInsightCard(title="Syllabus & resource gaps", detail=prepare, cited_refs=[], category="coverage"),
        PyqInsightCard(title="Performance & weak spots", detail=weak, cited_refs=[], category="weakness"),
        PyqInsightCard(title="Next best study step", detail=nxt, cited_refs=[], category="action"),
    ]
    headline = f"{subject_name}: {overview.papers_count} paper(s) analyzed · {overview.strategy.data_sufficiency.replace('_', ' ')}"
    brief = {
        "what_asked": asked,
        "how_asked": how_asked,
        "what_prepare": prepare,
        "what_weak": weak,
        "what_next": nxt,
    }
    return headline, brief, cards


async def generate_exam_intelligence(
    db: Session,
    *,
    subject_id: str,
    secret_store: SecretStore,
    verified_only: bool = False,
    force_refresh: bool = False,
) -> PyqExamIntelligenceOut:
    subj = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subj:
        raise NotFoundError("Subject", subject_id)

    overview = build_intelligence_overview(
        db, subject_id=subject_id, verified_only=verified_only
    )
    data_hash = overview.data_hash

    if not force_refresh:
        cached = (
            db.query(PyqInsightsCache)
            .filter(
                PyqInsightsCache.subject_id == subject_id,
                PyqInsightsCache.data_hash == data_hash,
            )
            .order_by(PyqInsightsCache.created_at.desc())
            .first()
        )
        if cached:
            try:
                body = json.loads(cached.summary_json)
                unv = json.loads(cached.unverified_numbers_json or "[]")
                return PyqExamIntelligenceOut(
                    subject_id=subject_id,
                    data_hash=data_hash,
                    model_used=cached.model_used,
                    cached=True,
                    verified_claims_ok=bool(cached.verified_claims_ok),
                    unverified_numbers=unv if isinstance(unv, list) else [],
                    data_sufficiency=overview.strategy.data_sufficiency,
                    headline=str(body.get("headline") or ""),
                    five_question_brief=body.get("five_question_brief") or {},
                    cards=[PyqInsightCard(**c) for c in (body.get("cards") or [])],
                    generated_at=cached.created_at,
                )
            except Exception:
                pass

    snapshot = _build_snapshot_for_llm(overview, subj.name)
    chat_p = get_active_chat_provider(db)
    fb_p = get_fallback_provider(db, "chat", exclude_id=chat_p.id if chat_p else None)
    attempts = [(p, p.chat_model) for p in (chat_p, fb_p) if p is not None and p.chat_model]

    headline, brief, cards = _build_offline_brief(overview, subj.name)
    model_used = "deterministic_offline"
    claims_ok = True
    unverified: list[str] = []

    if attempts and overview.questions_count > 0:
        prompt = (
            "You are the Exam Intelligence Analyst for ScoreOS.\n"
            "STRICT GROUNDING RULES:\n"
            "1. Use ONLY the numbers, percentages, years, papers, and facts inside the JSON snapshot below.\n"
            "2. NEVER invent probabilities, percentages, marks, or counts not in the snapshot.\n"
            "3. If `data_sufficiency` is 'insufficient_data' or 'limited', explicitly state that confidence is limited.\n"
            "4. Never claim an untested syllabus topic is unimportant.\n"
            "5. Cite paper/question refs exactly as shown in `refs` / `ref_a` / `ref_b`.\n\n"
            "Return strict JSON only:\n"
            '{"headline": "one crisp sentence", '
            '"five_question_brief": {'
            '"what_asked": "...", "how_asked": "...", "what_prepare": "...", "what_weak": "...", "what_next": "..."}, '
            '"cards": [{"title": "...", "detail": "...", "cited_refs": ["..."], "category": "asked|pattern|coverage|weakness|action"}]}\n\n'
            f"Deterministic Snapshot JSON:\n{json.dumps(snapshot, ensure_ascii=False)}"
        )
        t0 = time.monotonic()
        usage_out: dict[str, Any] = {}
        raw = ""
        used_p, used_m = attempts[0]
        for p, m in attempts:
            try:
                key = secret_store.decrypt(p.encrypted_api_key)
                usage_out.clear()
                raw = await complete_chat_text(
                    base_url=p.base_url,
                    api_key=key,
                    provider_type=p.provider_type,
                    model=str(m),
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.1,
                    max_tokens=1600,
                    timeout_seconds=60,
                    usage_out=usage_out,
                )
                used_p, used_m = p, m
                break
            except Exception as exc:
                logger.warning("Exam intelligence LLM attempt failed (%s): %s", m, exc)
        if raw:
            dur_ms = int((time.monotonic() - t0) * 1000)
            inp_tok = int(usage_out.get("prompt_tokens") or estimate_tokens(prompt))
            out_tok = int(usage_out.get("completion_tokens") or estimate_tokens(raw))
            record_usage_event(
                db,
                purpose="pyq_intelligence",
                provider_name=used_p.name,
                model=str(used_m),
                is_local=bool(used_p.is_local),
                subject_id=subject_id,
                input_tokens=inp_tok,
                output_tokens=out_tok,
                total_tokens=int(usage_out.get("total_tokens") or (inp_tok + out_tok)),
                tokens_estimated=not bool(usage_out.get("prompt_tokens")),
                duration_ms=dur_ms,
                commit=True,
            )
            try:
                parsed = _parse_ai_json_response(raw)
                cand_headline = str(parsed.get("headline") or "").strip() or headline
                cand_brief = parsed.get("five_question_brief")
                if not isinstance(cand_brief, dict):
                    cand_brief = brief
                raw_cards = parsed.get("cards") or []
                valid_cats = {"asked", "pattern", "coverage", "weakness", "action"}
                cand_cards = [
                    PyqInsightCard(
                        title=str(c.get("title") or "Insight")[:120],
                        detail=str(c.get("detail") or "")[:600],
                        cited_refs=[str(r) for r in (c.get("cited_refs") or []) if isinstance(r, str)][:6],
                        category=c.get("category") if c.get("category") in valid_cats else "asked",
                    )
                    for c in raw_cards
                    if isinstance(c, dict) and str(c.get("detail") or "").strip()
                ][:6]
                all_text = " ".join(
                    [cand_headline]
                    + [str(v) for v in cand_brief.values()]
                    + [f"{c.title} {c.detail}" for c in cand_cards]
                )
                claims_ok, unverified = verify_numeric_claims(all_text, snapshot)
                headline = cand_headline
                brief = {k: str(cand_brief.get(k) or brief.get(k, "")) for k in brief.keys()}
                cards = cand_cards or cards
                model_used = str(used_m)
            except Exception as exc:
                logger.warning("Exam intelligence JSON parse failed, using offline brief: %s", exc)

    now = utc_now()
    summary_payload = {
        "headline": headline,
        "five_question_brief": brief,
        "cards": [c.model_dump() for c in cards],
    }
    db.add(
        PyqInsightsCache(
            subject_id=subject_id,
            data_hash=data_hash,
            model_used=model_used,
            summary_json=json.dumps(summary_payload, ensure_ascii=False),
            verified_claims_ok=claims_ok,
            unverified_numbers_json=json.dumps(unverified),
            created_at=now,
        )
    )
    db.commit()

    return PyqExamIntelligenceOut(
        subject_id=subject_id,
        data_hash=data_hash,
        model_used=model_used,
        cached=False,
        verified_claims_ok=claims_ok,
        unverified_numbers=unverified,
        data_sufficiency=overview.strategy.data_sufficiency,
        headline=headline,
        five_question_brief=brief,
        cards=cards,
        generated_at=now,
    )
