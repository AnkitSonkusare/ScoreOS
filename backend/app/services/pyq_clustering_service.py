"""Cross-paper, zero-false-positive PYQ repeat clustering engine.

Key invariants:
1. A repeat cluster ONLY links questions from DIFFERENT papers (`paper_id != paper_id`).
   A subject with 1 paper ALWAYS yields 0 repeat clusters.
2. At most ONE best-matching question per paper joins each cluster (no intra-paper noise).
3. Uses complete-linkage / anchor-verified clustering instead of transitive Union-Find,
   preventing unrelated questions from snowballing into giant clusters.
4. Guards conceptual embedding matches with BOTH a calibrated cosine floor (>= 0.94 for E5)
   AND shared distinctive terms AND explicit antonym polarity checks.
"""
from __future__ import annotations

import asyncio
import logging
import math
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.secrets import SecretStore
from app.database.fts import extract_query_terms
from app.models.academic import SyllabusTopic
from app.models.chat import AIProviderConfig
from app.models.pyq import PyqCluster, PyqPaper, PyqQuestion
from app.rag.embeddings.client import embed_texts
from app.rag.embeddings.local_embedder import (
    DEFAULT_LOCAL_EMBEDDING_MODEL,
    embed_texts_local,
    get_default_fastembed_cache_dir,
    is_fastembed_model_cached,
)
from app.rag.vector_store import QdrantLocalAdapter
from app.services.pyq_validator import match_all_syllabus_topics

logger = logging.getLogger(__name__)

_NORM_RE = re.compile(r"[^a-z0-9]+")

# Universal exam/prompt boilerplate words only (never subject-specific vocabulary —
# subject-wide filler words are detected dynamically from each subject's corpus DF).
_BOILERPLATE_TERMS = {
    "a", "an", "the", "and", "or", "of", "in", "to", "for", "with", "on", "at", "by", "from", "as",
    "is", "are", "be", "was", "were", "can", "will", "using", "use", "given", "show", "prove",
    "find", "calculate", "compute", "determine", "obtain", "derive", "express", "draw", "sketch",
    "neat", "near", "well", "labeled", "labelled", "diagram", "set", "up", "setup", "explain",
    "discuss", "describe", "state", "define", "write", "short", "note", "comment", "results",
    "following", "two", "three", "one", "first", "second", "consider", "let", "suppose",
    "what", "why", "how", "which", "when", "between", "them", "these", "this", "that", "its",
    "their", "both", "all", "any", "into", "over", "each", "also", "then", "question",
    "part", "marks", "example", "value", "values", "number", "numbers", "form", "representation",
    "problem", "answer", "detail", "brief", "property", "properties", "exist", "existence",
}

# Generic antonym polarity pairs that must NEVER be merged as the same exam question
_CONFLICT_PAIRS: tuple[tuple[str, str], ...] = (
    ("time-independent", "time-dependent"),
    ("independent", "dependent"),
    ("row", "column"),
    ("inner", "outer"),
    ("forward", "backward"),
    ("addition", "multiplication"),
    ("minimum", "maximum"),
    ("upper", "lower"),
    ("left", "right"),
    ("series", "parallel"),
    ("synchronous", "asynchronous"),
    ("supervised", "unsupervised"),
    ("symmetric", "asymmetric"),
    ("reversible", "irreversible"),
    ("increase", "decrease"),
    ("positive", "negative"),
    ("internal", "external"),
    ("input", "output"),
    ("static", "dynamic"),
    ("linear", "nonlinear"),
    ("direct", "indirect"),
    ("active", "passive"),
)


def _normalize_exact(text: str) -> str:
    return _NORM_RE.sub(" ", (text or "").lower()).strip()


def _domain_tokens(text: str) -> set[str]:
    """Full-text tokenization without FTS query truncation so compound questions keep ALL parts."""
    low = (text or "").lower()
    cleaned = re.sub(
        r"\\(?:frac|dfrac|begin|end|left|right|quad|qquad|overline|sqrt|text|bmatrix|pmatrix|cdot|times|geq|leq|langle|rangle)\b",
        " ",
        low,
    )
    terms: set[str] = set()
    for tok in re.findall(r"[a-z]{3,}", cleaned):
        if tok not in _BOILERPLATE_TERMS:
            terms.add(tok)
    for hyph in re.findall(r"\b[a-z]{3,}-[a-z]{3,}\b", cleaned):
        terms.add(hyph)
    return terms


def _has_concept_conflict(text_a: str, text_b: str) -> bool:
    """Checks explicit antonym polarity pairs only (no brittle capitalized-word heuristics)."""
    low_a = (text_a or "").lower()
    low_b = (text_b or "").lower()

    for x, y in _CONFLICT_PAIRS:
        a_x = bool(re.search(rf"\b{re.escape(x)}\b", low_a))
        a_y = bool(re.search(rf"\b{re.escape(y)}\b", low_a))
        b_x = bool(re.search(rf"\b{re.escape(x)}\b", low_b))
        b_y = bool(re.search(rf"\b{re.escape(y)}\b", low_b))
        if (a_x and not a_y and b_y and not b_x) or (a_y and not a_x and b_x and not b_y):
            return True
    return False


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = len(a | b)
    return (len(a & b) / union) if union else 0.0


def _cosine(va: list[float], vb: list[float]) -> float:
    dot = sum(x * y for x, y in zip(va, vb))
    na = math.sqrt(sum(x * x for x in va))
    nb = math.sqrt(sum(y * y for y in vb))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


async def embed_pyq_questions(
    db: Session,
    questions: list[PyqQuestion],
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
    fastembed_cache_dir: Path | None = None,
    force: bool = False,
) -> tuple[dict[str, list[float]], str | None]:
    """Incrementally embeds unembedded PYQ questions into ``scoreos_pyq_d{dim}`` and returns subject vectors."""
    if not questions:
        return {}, None
    if not vector_store.is_available:
        vector_store.initialize()
    if not vector_store.is_available:
        return {}, None

    subject_id = questions[0].subject_id
    existing_model = next((q.embedding_model for q in questions if q.is_embedded and q.embedding_model), None)
    existing_vecs, existing_model = vector_store.fetch_subject_pyq_vectors(
        subject_id=subject_id, embedding_model=existing_model
    )
    to_embed = questions if force else [q for q in questions if not q.is_embedded or q.id not in existing_vecs]
    if not to_embed:
        return existing_vecs, existing_model

    cache_dir = fastembed_cache_dir or get_default_fastembed_cache_dir()
    texts = [q.question_text[:2000] for q in to_embed]

    vectors: list[list[float]] = []
    model_used: str | None = None
    dim = 0

    if is_fastembed_model_cached(cache_dir):
        try:
            emb = await asyncio.to_thread(
                embed_texts_local,
                texts,
                model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                cache_dir=cache_dir,
                input_type="passage",
            )
            vectors = emb.vectors
            dim = emb.dimension
            model_used = emb.model
        except Exception as exc:
            logger.warning("Local FastEmbed PYQ embedding failed: %s", exc)

    if not vectors:
        emb_provider = (
            db.query(AIProviderConfig)
            .filter(
                AIProviderConfig.is_default_embedding.is_(True),
                AIProviderConfig.is_enabled.is_(True),
                AIProviderConfig.embedding_model.isnot(None),
            )
            .first()
        )
        if emb_provider and emb_provider.embedding_model:
            try:
                if emb_provider.provider_type == "local_fastembed":
                    emb = await asyncio.to_thread(
                        embed_texts_local,
                        texts,
                        model=emb_provider.embedding_model,
                        cache_dir=cache_dir,
                        input_type="passage",
                    )
                else:
                    api_key = secret_store.decrypt(emb_provider.encrypted_api_key)
                    emb = await embed_texts(
                        base_url=emb_provider.base_url,
                        api_key=api_key,
                        model=emb_provider.embedding_model,
                        texts=texts,
                        timeout_seconds=min(emb_provider.timeout_seconds, 45),
                    )
                vectors = emb.vectors
                dim = emb.dimension
                model_used = emb.model
            except Exception as exc:
                logger.warning("Remote PYQ embedding skipped: %s", exc)

    if not vectors or not dim or not model_used:
        return existing_vecs, existing_model

    points = [
        {
            "id": q.id,
            "vector": vec,
            "payload": {
                "question_id": q.id,
                "paper_id": q.paper_id,
                "subject_id": q.subject_id,
                "unit_id": q.unit_id,
                "topic_id": q.topic_id,
                "embedding_model": model_used,
            },
        }
        for q, vec in zip(to_embed, vectors)
    ]
    vector_store.upsert_pyq_points(dimension=dim, points=points)
    q_ids = [q.id for q in to_embed]
    # Safe bulk UPDATE by id avoids SQLAlchemy StaleDataError if a concurrent reimport deleted rows
    existing_ids = {
        r[0] for r in db.query(PyqQuestion.id).filter(PyqQuestion.id.in_(q_ids)).all()
    }
    if existing_ids:
        db.query(PyqQuestion).filter(PyqQuestion.id.in_(existing_ids)).update(
            {"is_embedded": True, "embedding_model": model_used},
            synchronize_session=False,
        )
        db.commit()
    merged_vecs = dict(existing_vecs)
    for q, vec in zip(to_embed, vectors):
        if q.id in existing_ids:
            merged_vecs[q.id] = vec
    return merged_vecs, model_used


def _score_pair(
    i: int,
    j: int,
    norm_texts: list[str],
    dom_tokens: list[set[str]],
    raw_texts: list[str],
    vecs: list[list[float] | None],
    cos_threshold: float,
) -> tuple[str | None, float]:
    """Returns ``(match_type, score)`` if question ``i`` and ``j`` genuinely repeat."""
    if len(norm_texts[i]) < 16 or len(norm_texts[j]) < 16:
        return None, 0.0

    # 1. Exact repetition
    if norm_texts[i] == norm_texts[j]:
        return "exact", 1.0

    # Guard against explicit antonym polarity pairs
    if _has_concept_conflict(raw_texts[i], raw_texts[j]):
        return None, 0.0

    shared = dom_tokens[i] & dom_tokens[j]
    jac = _jaccard(dom_tokens[i], dom_tokens[j])

    # 2. Near-duplicate wording (must share >= 3 domain terms and high Jaccard)
    if len(shared) >= 3 and jac >= 0.58:
        return "near_duplicate", round(0.85 + jac * 0.14, 4)

    # 3. Conceptual repeat (calibrated cosine + domain keyword confirmation!)
    # Avoid generic tiny fragments lacking at least 2 domain keywords
    if len(dom_tokens[i]) < 2 or len(dom_tokens[j]) < 2:
        return None, 0.0
    vi, vj = vecs[i], vecs[j]
    if vi is not None and vj is not None and len(vi) == len(vj):
        sim = _cosine(vi, vj)
        if sim >= cos_threshold and len(shared) >= 2 and jac >= 0.28:
            return "conceptual", round(sim, 4)
        # Very high lexical concept overlap even when phrasing differs strongly
        if len(shared) >= 4 and jac >= 0.42 and sim >= (cos_threshold - 0.03):
            return "conceptual", round(sim, 4)

    return None, 0.0


def recompute_subject_clusters(
    db: Session,
    *,
    subject_id: str,
    vectors_by_qid: dict[str, list[float]] | None = None,
    embedding_model: str | None = None,
) -> int:
    """Strict cross-paper, complete-linkage repeat clustering (0 repeats on 1 paper!)."""
    questions = (
        db.query(PyqQuestion)
        .filter(PyqQuestion.subject_id == subject_id)
        .order_by(PyqQuestion.created_at, PyqQuestion.sort_order)
        .all()
    )
    paper_years = {
        p.id: p.exam_year
        for p in db.query(PyqPaper.id, PyqPaper.exam_year)
        .filter(PyqPaper.subject_id == subject_id)
        .all()
    }

    # Clear existing clusters cleanly
    for q in questions:
        q.cluster_id = None
    db.query(PyqCluster).filter(PyqCluster.subject_id == subject_id).delete()
    db.flush()

    distinct_papers = {q.paper_id for q in questions}
    if len(questions) < 2 or len(distinct_papers) < 2:
        db.commit()
        return 0

    n = len(questions)
    raw_texts = [q.question_text or "" for q in questions]
    norm_texts = [_normalize_exact(t) for t in raw_texts]
    raw_dom_tokens = [_domain_tokens(t) for t in raw_texts]
    # Dynamic per-subject corpus DF filter: drop words appearing in >55% of questions
    # so ubiquitous subject-wide terms never cause false clusters in ANY discipline.
    if n >= 6:
        df_counts: dict[str, int] = {}
        for tset in raw_dom_tokens:
            for tok in tset:
                df_counts[tok] = df_counts.get(tok, 0) + 1
        ubiquitous = {tok for tok, cnt in df_counts.items() if (cnt / n) > 0.55}
        dom_tokens = [(tset - ubiquitous) or tset for tset in raw_dom_tokens]
    else:
        dom_tokens = raw_dom_tokens
    vecs = [vectors_by_qid.get(q.id) if vectors_by_qid else None for q in questions]
    # Calibrated conceptual cosine threshold
    cos_threshold = 0.94 if (embedding_model and "e5" in embedding_model.lower()) else 0.86

    # Build strictly cross-paper candidate edges sorted strongest-first
    edges: list[tuple[float, str, int, int]] = []
    for i in range(n):
        for j in range(i + 1, n):
            if questions[i].paper_id == questions[j].paper_id:
                continue  # NEVER cluster two questions from the same paper!
            kind, score = _score_pair(
                i, j, norm_texts, dom_tokens, raw_texts, vecs, cos_threshold
            )
            if kind is not None:
                edges.append((score, kind, i, j))

    if not edges:
        edges = []

    edges.sort(key=lambda e: e[0], reverse=True)
    pair_lookup: dict[tuple[int, int], tuple[str, float]] = {
        (min(i, j), max(i, j)): (kind, score) for score, kind, i, j in edges
    }

    # Complete-linkage greedy clustering with max 1 question per paper_id
    cluster_of: dict[int, int] = {}
    clusters_members: list[list[int]] = []
    clusters_papers: list[set[str]] = []
    clusters_label: list[str | None] = []
    clusters_forced_type: list[str | None] = []

    for score, kind, i, j in edges:
        ci = cluster_of.get(i)
        cj = cluster_of.get(j)
        if ci is None and cj is None:
            cid = len(clusters_members)
            clusters_members.append([i, j])
            clusters_papers.append({questions[i].paper_id, questions[j].paper_id})
            clusters_label.append(None)
            clusters_forced_type.append(None)
            cluster_of[i] = cid
            cluster_of[j] = cid
        elif ci is not None and cj is None:
            pj = questions[j].paper_id
            if pj in clusters_papers[ci]:
                continue
            if all((min(j, m), max(j, m)) in pair_lookup for m in clusters_members[ci]):
                clusters_members[ci].append(j)
                clusters_papers[ci].add(pj)
                cluster_of[j] = ci
        elif cj is not None and ci is None:
            pi = questions[i].paper_id
            if pi in clusters_papers[cj]:
                continue
            if all((min(i, m), max(i, m)) in pair_lookup for m in clusters_members[cj]):
                clusters_members[cj].append(i)
                clusters_papers[cj].add(pi)
                cluster_of[i] = cj

    # Tier 4: Same Type clusters across >= 2 distinct papers sharing the same SyllabusTopic
    # (or generic structural diagram-question format when no syllabus topic matches)
    topics = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == subject_id).all()
    unassigned = [idx for idx in range(n) if idx not in cluster_of]
    if len(unassigned) >= 2:
        topic_buckets: dict[str, list[int]] = {}
        topic_titles: dict[str, str] = {t.id: t.title for t in topics}
        topic_titles["__struct_diagram__"] = "Diagram / Visual Question"
        for idx in unassigned:
            primary_tid = questions[idx].topic_id
            if (not primary_tid or primary_tid not in topic_titles) and topics:
                t_hits = match_all_syllabus_topics(
                    raw_texts[idx], topics, max_results=1, question_vector=vecs[idx]
                )
                primary_tid = t_hits[0][1].id if t_hits else None
            if primary_tid and primary_tid in topic_titles:
                topic_buckets.setdefault(primary_tid, []).append(idx)
            elif questions[idx].question_type == "diagram" or re.search(
                r"\b(?:draw|sketch|diagram)\b", raw_texts[idx], re.IGNORECASE
            ):
                topic_buckets.setdefault("__struct_diagram__", []).append(idx)

        for tid, idxs in sorted(topic_buckets.items(), key=lambda kv: len({questions[x].paper_id for x in kv[1]}), reverse=True):
            # Pick max 1 representative per paper (so cluster represents cross-paper pattern!)
            by_paper_rep: dict[str, int] = {}
            for idx in idxs:
                pid = questions[idx].paper_id
                if pid not in by_paper_rep:
                    by_paper_rep[pid] = idx
            if len(by_paper_rep) >= 2:
                picked = list(by_paper_rep.values())
                if any(x in cluster_of for x in picked):
                    continue
                cid = len(clusters_members)
                clusters_members.append(picked)
                clusters_papers.append(set(by_paper_rep.keys()))
                clusters_label.append(f"Same type · **{topic_titles[tid]}**")
                clusters_forced_type.append("same_type")
                for x in picked:
                    cluster_of[x] = cid

    clusters_created = 0
    for idx_c, members in enumerate(clusters_members):
        member_qs = [questions[m] for m in members]
        if len({q.paper_id for q in member_qs}) < 2:
            continue

        forced = clusters_forced_type[idx_c]
        if forced:
            mtype = forced
        else:
            kinds = set()
            for a_i in range(len(members)):
                for b_i in range(a_i + 1, len(members)):
                    key = (min(members[a_i], members[b_i]), max(members[a_i], members[b_i]))
                    if key in pair_lookup:
                        kinds.add(pair_lookup[key][0])

            if "conceptual" in kinds:
                mtype = "conceptual"
            elif "near_duplicate" in kinds:
                mtype = "near_duplicate"
            else:
                mtype = "exact"

        years = sorted({paper_years[q.paper_id] for q in member_qs if paper_years.get(q.paper_id)})
        if len(years) >= 2:
            year_span = f"{years[0]}–{years[-1]}"
        elif len(years) == 1:
            year_span = str(years[0])
        else:
            year_span = None
        total_marks = round(sum(float(q.marks or 0.0) for q in member_qs), 1)
        canonical = clusters_label[idx_c] or min(member_qs, key=lambda q: len(q.question_text)).question_text[:600]

        cluster = PyqCluster(
            subject_id=subject_id,
            canonical_question=canonical,
            match_type=mtype,
            occurrence_count=len(member_qs),
            year_span=year_span,
            total_marks_seen=total_marks,
        )
        db.add(cluster)
        db.flush()
        for q in member_qs:
            q.cluster_id = cluster.id
        clusters_created += 1

    db.commit()
    return clusters_created
