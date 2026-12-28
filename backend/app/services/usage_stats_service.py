from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.academic import Subject
from app.models.adaptive import KnowledgeGap, UsageEvent
from app.models.chat import Conversation, Message
from app.models.document import Document
from app.schemas.adaptive import (
    UsageDailyPoint,
    UsageHistoryItem,
    UsageModelBreakdown,
    UsagePurposeBreakdown,
    UsageStatsOut,
    UsageSubjectBreakdown,
)

PURPOSE_LABELS: dict[str, str] = {
    "chat": "AI Chat",
    "vision_page": "Vision Page Reading",
    "embeddings": "Embeddings",
    "memory_summary": "Chat Memory Summary",
    "gap_extractor": "Background Gap Extractor",
    "syllabus_import": "Syllabus Import",
    "pyq_import": "PYQ Paper Import",
}


def estimate_tokens(text: str | None) -> int:
    if not text:
        return 0
    s = text.strip()
    if not s:
        return 0
    return max(1, round(len(s) / 4))


def record_usage_event(
    db: Session,
    *,
    purpose: str,
    provider_name: str | None = None,
    model: str | None = None,
    is_local: bool = False,
    subject_id: str | None = None,
    conversation_id: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int | None = None,
    tokens_estimated: bool = True,
    duration_ms: int = 0,
    commit: bool = True,
) -> UsageEvent:
    inp = max(0, int(input_tokens or 0))
    out = max(0, int(output_tokens or 0))
    tot = max(0, int(total_tokens if total_tokens is not None else inp + out))
    ev = UsageEvent(
        purpose=purpose,
        provider_name=provider_name,
        model=model,
        is_local=bool(is_local),
        subject_id=subject_id,
        conversation_id=conversation_id,
        input_tokens=inp,
        output_tokens=out,
        total_tokens=tot,
        tokens_estimated=bool(tokens_estimated),
        duration_ms=max(0, int(duration_ms or 0)),
    )
    db.add(ev)
    if commit:
        db.commit()
    return ev


def get_usage_stats(db: Session, *, days: int = 30) -> UsageStatsOut:
    """Computes real token consumption, latency, and AI call history from SQLite."""
    now = datetime.now(timezone.utc)
    since: datetime | None = (now - timedelta(days=days)) if days > 0 else None

    q = db.query(UsageEvent).filter(UsageEvent.purpose != "study_time")
    if since is not None:
        q = q.filter(UsageEvent.created_at >= since)
    events = q.all()

    total_tokens = 0
    input_tokens = 0
    output_tokens = 0
    exact_calls = 0
    estimated_calls = 0
    total_ai_calls = 0
    total_ai_latency_ms = 0
    chat_latency_sum = 0
    chat_latency_count = 0
    doc_proc_ms_events = 0

    by_purpose_map: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_calls": 0,
            "duration_ms": 0,
        }
    )
    by_model_map: dict[tuple[str, str, bool], dict[str, int]] = defaultdict(
        lambda: {
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_calls": 0,
            "duration_ms": 0,
        }
    )
    by_subject_tokens: dict[str | None, int] = defaultdict(int)
    daily_map: dict[str, dict[str, int]] = defaultdict(lambda: {"tokens": 0, "ai_calls": 0})

    for ev in events:
        day_str = ev.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d")
        total_ai_calls += 1
        inp = int(ev.input_tokens or 0)
        out = int(ev.output_tokens or 0)
        tot = int(ev.total_tokens or 0)
        dur = int(ev.duration_ms or 0)

        input_tokens += inp
        output_tokens += out
        total_tokens += tot
        total_ai_latency_ms += dur

        if ev.tokens_estimated:
            estimated_calls += 1
        else:
            exact_calls += 1

        if ev.purpose == "chat" and dur > 0:
            chat_latency_sum += dur
            chat_latency_count += 1
        if ev.purpose == "vision_page":
            doc_proc_ms_events += dur

        p_bucket = by_purpose_map[ev.purpose]
        p_bucket["calls"] += 1
        p_bucket["input_tokens"] += inp
        p_bucket["output_tokens"] += out
        p_bucket["total_tokens"] += tot
        p_bucket["duration_ms"] += dur
        if ev.tokens_estimated:
            p_bucket["estimated_calls"] += 1

        m_key = (
            ev.provider_name or ("Local Engine" if ev.is_local else "Unknown"),
            ev.model or "unspecified",
            bool(ev.is_local),
        )
        m_bucket = by_model_map[m_key]
        m_bucket["calls"] += 1
        m_bucket["input_tokens"] += inp
        m_bucket["output_tokens"] += out
        m_bucket["total_tokens"] += tot
        m_bucket["duration_ms"] += dur
        if ev.tokens_estimated:
            m_bucket["estimated_calls"] += 1

        by_subject_tokens[ev.subject_id] += tot
        daily_map[day_str]["tokens"] += tot
        daily_map[day_str]["ai_calls"] += 1

    doc_q = db.query(Document)
    if since is not None:
        doc_q = doc_q.filter(Document.uploaded_at >= since)
    docs = doc_q.all()
    pages_parsed_count = sum(int(d.page_count or 0) for d in docs)
    total_doc_processing_ms = sum(int(d.processing_ms or 0) for d in docs) or doc_proc_ms_events

    conv_q = db.query(Conversation)
    msg_q = db.query(Message)
    if since is not None:
        conv_q = conv_q.filter(Conversation.created_at >= since)
        msg_q = msg_q.filter(Message.created_at >= since)
    convs = conv_q.all()
    msgs = msg_q.all()
    conv_subject_map = {c.id: c.subject_id for c in db.query(Conversation.id, Conversation.subject_id).all()}

    user_msgs = sum(1 for m in msgs if m.role == "user")
    assistant_msgs = sum(1 for m in msgs if m.role == "assistant")

    if chat_latency_count == 0:
        msg_durs = [int(m.duration_ms) for m in msgs if m.role == "assistant" and m.duration_ms]
        if msg_durs:
            chat_latency_sum = sum(msg_durs)
            chat_latency_count = len(msg_durs)

    subj_msgs: dict[str | None, int] = defaultdict(int)
    subj_convs: dict[str | None, int] = defaultdict(int)
    for c in convs:
        subj_convs[c.subject_id] += 1
    for m in msgs:
        subj_msgs[conv_subject_map.get(m.conversation_id)] += 1

    subjects_map = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    open_gaps_all = db.query(KnowledgeGap).filter(KnowledgeGap.status.in_(["open", "improving"])).all()
    subj_gaps: dict[str | None, int] = defaultdict(int)
    for g in open_gaps_all:
        subj_gaps[g.subject_id] += 1

    all_subj_keys = (
        set(by_subject_tokens.keys())
        | set(subj_msgs.keys())
        | set(subj_convs.keys())
        | set(subj_gaps.keys())
    )
    by_subject: list[UsageSubjectBreakdown] = []
    for sid in all_subj_keys:
        if sid is None and by_subject_tokens[sid] == 0 and subj_msgs[sid] == 0 and subj_gaps[sid] == 0:
            continue
        by_subject.append(
            UsageSubjectBreakdown(
                subject_id=sid,
                subject_name=subjects_map.get(sid, "General / Entire Library") if sid else "General / Entire Library",
                total_tokens=by_subject_tokens[sid],
                messages_count=subj_msgs[sid],
                conversations_count=subj_convs[sid],
                open_gaps_count=subj_gaps[sid],
            )
        )
    by_subject.sort(key=lambda x: (x.total_tokens, x.messages_count), reverse=True)

    by_purpose = [
        UsagePurposeBreakdown(
            purpose=p,
            label=PURPOSE_LABELS.get(p, p.replace("_", " ").title()),
            calls=b["calls"],
            input_tokens=b["input_tokens"],
            output_tokens=b["output_tokens"],
            total_tokens=b["total_tokens"],
            estimated_calls=b["estimated_calls"],
            duration_ms=b["duration_ms"],
        )
        for p, b in sorted(by_purpose_map.items(), key=lambda kv: kv[1]["total_tokens"], reverse=True)
    ]

    by_model = [
        UsageModelBreakdown(
            provider_name=k[0],
            model=k[1],
            is_local=k[2],
            calls=b["calls"],
            input_tokens=b["input_tokens"],
            output_tokens=b["output_tokens"],
            total_tokens=b["total_tokens"],
            avg_duration_ms=round(b["duration_ms"] / b["calls"]) if b["calls"] else 0,
            estimated_calls=b["estimated_calls"],
        )
        for k, b in sorted(by_model_map.items(), key=lambda kv: kv[1]["total_tokens"], reverse=True)
    ]

    daily_series: list[UsageDailyPoint] = []
    if days > 0:
        span = min(days, 90)
        start_day = (now - timedelta(days=span - 1)).date()
        for i in range(span):
            d = (start_day + timedelta(days=i)).isoformat()
            bucket = daily_map.get(d)
            daily_series.append(
                UsageDailyPoint(
                    date=d,
                    tokens=bucket["tokens"] if bucket else 0,
                    ai_calls=bucket["ai_calls"] if bucket else 0,
                )
            )
    else:
        for d in sorted(daily_map.keys())[-90:]:
            bucket = daily_map[d]
            daily_series.append(
                UsageDailyPoint(
                    date=d,
                    tokens=bucket["tokens"],
                    ai_calls=bucket["ai_calls"],
                )
            )

    recent_ai_events = sorted(events, key=lambda e: e.created_at, reverse=True)[:25]
    recent_history = [
        UsageHistoryItem(
            id=ev.id,
            purpose=ev.purpose,
            label=PURPOSE_LABELS.get(ev.purpose, ev.purpose.replace("_", " ").title()),
            provider_name=ev.provider_name or ("Local Engine" if ev.is_local else "Unknown"),
            model=ev.model or "unspecified",
            is_local=bool(ev.is_local),
            subject_name=subjects_map.get(ev.subject_id) if ev.subject_id else None,
            input_tokens=int(ev.input_tokens or 0),
            output_tokens=int(ev.output_tokens or 0),
            total_tokens=int(ev.total_tokens or 0),
            tokens_estimated=bool(ev.tokens_estimated),
            duration_ms=int(ev.duration_ms or 0),
            created_at=ev.created_at,
        )
        for ev in recent_ai_events
    ]

    return UsageStatsOut(
        window_days=days,
        total_tokens=total_tokens,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        exact_token_calls=exact_calls,
        estimated_token_calls=estimated_calls,
        total_ai_calls=total_ai_calls,
        total_ai_latency_ms=total_ai_latency_ms,
        avg_chat_latency_ms=round(chat_latency_sum / chat_latency_count) if chat_latency_count else 0,
        total_doc_processing_ms=total_doc_processing_ms,
        conversations_count=len(convs),
        user_messages_count=user_msgs,
        assistant_messages_count=assistant_msgs,
        documents_count=len(docs),
        pages_parsed_count=pages_parsed_count,
        by_purpose=by_purpose,
        by_model=by_model,
        by_subject=by_subject,
        daily_series=daily_series,
        recent_history=recent_history,
    )


def reset_usage_stats(db: Session) -> dict[str, int]:
    deleted = db.query(UsageEvent).delete()
    db.commit()
    return {"deleted_events": int(deleted)}
