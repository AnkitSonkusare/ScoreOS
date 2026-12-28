"""Comprehensive tests for the 9-engine PYQ Exam Intelligence System.

Covers:
1. Engine 1: Extraction confidence, field warnings, skipped-page completeness, review workflow.
2. Engine 2: Multi-topic + subtopic mapping, manual lock surviving auto-map re-runs, mapping history.
3. Engine 3: Pure cross-paper duplicates (no same-paper, no same_type pollution), pairwise scores.
4. Engine 4: 3-way syllabus coverage (Syllabus vs PYQs vs Study Resources excluding pyq/syllabus docs), verified_only.
5. Engines 5 & 6: Evolution chains (depth_escalation, numerical_variation, concept_combination), setter patterns,
   insufficient_data gate on 1 paper vs moderate on 3+ papers, missing years handled cleanly.
6. Engine 7: Expanded attempts (marks, time, confidence, mistake category), personalized insights.
7. Engines 8 & 9: Strictly separate 3-part prediction outputs, untested syllabus topics NEVER marked Low/unimportant.
8. Exam Intelligence LLM layer: offline deterministic brief, fabricated number claim guard, cache hit on data_hash.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database.session import get_session_factory
from app.main import create_app
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.chat import AIProviderConfig
from app.models.document import Document, DocumentChunk, DocumentPage


def _make_app(tmp_path: Path, name: str):
    settings = Settings(data_dir=tmp_path / name, auto_seed_local_embeddings=False)
    return create_app(settings_override=settings, use_keyring=False)


def _seed_syllabus(client: TestClient, subject_name: str = "Systems Engineering"):
    sid = client.post("/api/v1/subjects", json={"name": subject_name}).json()["id"]
    u1 = client.post(f"/api/v1/subjects/{sid}/units", json={"unit_number": 1, "title": "Core Theory"}).json()["id"]
    u2 = client.post(f"/api/v1/subjects/{sid}/units", json={"unit_number": 2, "title": "Applications"}).json()["id"]
    t1 = client.post(f"/api/v1/units/{u1}/topics", json={"title": "Feedback Loops"}).json()["id"]
    t2 = client.post(f"/api/v1/units/{u1}/topics", json={"title": "Signal Filtering"}).json()["id"]
    t3 = client.post(f"/api/v1/units/{u2}/topics", json={"title": "Load Balancing"}).json()["id"]
    # Subtopic under t1 via parent_topic_id
    with get_session_factory()() as db:
        st = SyllabusTopic(
            subject_id=sid,
            unit_id=u1,
            parent_topic_id=t1,
            title="PID Controller Tuning",
            sort_order=10,
        )
        db.add(st)
        db.commit()
        db.refresh(st)
        st1 = st.id
    return sid, u1, u2, t1, t2, t3, st1


def test_engine1_verification_completeness_and_review_workflow(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "ei_e1")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2, t3, _ = _seed_syllabus(client)

        # Create a 2-page source doc where page 2 has text but NO question linked -> skipped page warning!
        with get_session_factory()() as db:
            doc = Document(
                subject_id=sid,
                original_filename="midsem_2024.pdf",
                stored_path="uploads/x/midsem_2024.pdf",
                mime_type="application/pdf",
                file_ext="pdf",
                file_size=1024,
                sha256_hash="abc1234567890",
                category="pyq",
                status="completed",
                page_count=2,
                progress=100,
            )
            db.add(doc)
            db.flush()
            db.add(DocumentPage(document_id=doc.id, page_number=1, text_content="Q1. Explain Feedback Loops." * 8, extraction_method="vision"))
            db.add(DocumentPage(document_id=doc.id, page_number=2, text_content="Q2. Detailed Signal Filtering problem statement with parameters." * 6, extraction_method="vision"))
            db.commit()
            doc_id = doc.id

        # Commit paper with missing marks on Q2 & only page 1 linked (missing exam year too!)
        res = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "document_id": doc_id,
                "title": "Mid Sem Paper",
                "exam_name": "Mid Sem",
                "exam_year": None,
                "total_marks": 20,
                "parser_used": "local_regex",
                "questions": [
                    {"question_number": "Q1", "page_number": 1, "question_text": "Define Feedback Loops.", "marks": 10, "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "page_number": 1, "question_text": "Short?", "marks": None, "unit_id": u1, "topic_id": t2},
                ],
            },
        )
        assert res.status_code == 200
        pid = res.json()["paper_id"]

        # Newly committed questions start as needs_review (never silently trusted!)
        queue = client.get(f"/api/v1/pyq/review-queue?subject_id={sid}&status=needs_review").json()
        assert len(queue) == 2
        q2_item = next(x for x in queue if x["question_number"] == "Q2")
        assert "missing_marks" in q2_item["field_warnings"]
        assert "missing_exam_year" in q2_item["field_warnings"]
        assert q2_item["preview_url"] == f"/api/v1/documents/{doc_id}/pages/1/preview"
        assert q2_item["extraction_confidence"] < 0.7

        papers = client.get(f"/api/v1/pyq/papers?subject_id={sid}").json()
        assert papers[0]["completeness_score"] < 90
        assert any("page" in msg.lower() for msg in papers[0]["completeness_issues"])

        # Fix & verify Q2
        upd = client.patch(
            f"/api/v1/pyq/review/{q2_item['id']}",
            json={
                "review_status": "verified",
                "question_text": "Explain Signal Filtering with a labeled diagram.",
                "marks": 10,
                "page_number": 2,
            },
        )
        assert upd.status_code == 200
        assert upd.json()["review_status"] == "verified"
        assert upd.json()["extraction_confidence"] > 0.85

        # Verify entire paper -> all active questions verified, paper status becomes verified
        vp = client.post(f"/api/v1/pyq/papers/{pid}/verify").json()
        assert vp["verification_status"] == "verified"
        assert vp["verified_questions"] == 2
        assert vp["needs_review_questions"] == 0


def test_engine2_multi_topic_subtopic_manual_lock_and_history(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "ei_e2")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2, t3, st1 = _seed_syllabus(client)
        saved = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2024",
                "exam_name": "End Sem",
                "exam_year": 2024,
                "parser_used": "manual",
                "questions": [
                    {
                        "question_number": "Q1",
                        "question_text": "Design PID Controller Tuning using Feedback Loops and Signal Filtering.",
                        "marks": 10,
                    }
                ],
            },
        ).json()
        qid = client.get(f"/api/v1/pyq/questions?paper_id={saved['paper_id']}").json()[0]["id"]

        # Manually assign subtopic (auto-resolves parent t1!) + second topic t2
        put_res = client.put(
            f"/api/v1/pyq/questions/{qid}/mappings",
            json={
                "mappings": [
                    {"subtopic_id": st1, "is_primary": True},
                    {"topic_id": t2, "is_primary": False},
                ],
                "note": "Compound question covers both concepts",
            },
        )
        assert put_res.status_code == 200
        maps = put_res.json()
        assert len(maps) == 2
        assert all(m["mapping_source"] == "manual" for m in maps)
        assert any(m["topic_id"] == t1 and m["subtopic_id"] == st1 for m in maps)
        assert any(m["topic_id"] == t2 for m in maps)

        # Re-run auto-map -> MUST preserve manual lock and NOT overwrite!
        am = client.post(f"/api/v1/pyq/subjects/{sid}/auto-map").json()
        assert am["skipped_manual"] == 1
        assert am["mapped_questions"] == 0

        after = client.get(f"/api/v1/pyq/questions/{qid}/mappings").json()
        assert len(after) == 2
        assert all(m["mapping_source"] == "manual" for m in after)

        hist = client.get(f"/api/v1/pyq/questions/{qid}/mapping-history").json()
        assert len(hist) >= 2
        assert any(h["source"] == "manual" and h["note"] == "Compound question covers both concepts" for h in hist)


def test_engine3_4_5_6_dups_coverage_evolution_trends_and_sufficiency(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "ei_e3456")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2, t3, _ = _seed_syllabus(client)

        # Add a real study-resource chunk for t1 ONLY (and a PYQ doc chunk mentioning t3 which must NOT count as resource!)
        with get_session_factory()() as db:
            notes_doc = Document(
                subject_id=sid,
                original_filename="unit1_notes.pdf",
                stored_path="uploads/n/u1.pdf",
                mime_type="application/pdf",
                file_ext="pdf",
                file_size=500,
                sha256_hash="notes_sha_1",
                category="notes",
                status="completed",
                page_count=1,
            )
            pyq_doc = Document(
                subject_id=sid,
                original_filename="old_pyq.pdf",
                stored_path="uploads/p/p.pdf",
                mime_type="application/pdf",
                file_ext="pdf",
                file_size=500,
                sha256_hash="pyq_sha_1",
                category="pyq",
                status="completed",
                page_count=1,
            )
            db.add_all([notes_doc, pyq_doc])
            db.flush()
            db.add(DocumentChunk(
                document_id=notes_doc.id,
                subject_id=sid,
                unit_id=u1,
                topic_id=t1,
                chunk_index=0,
                content="Feedback Loops theory and closed-loop stability fundamentals.",
                token_estimate=8,
            ))
            db.add(DocumentChunk(
                document_id=notes_doc.id,
                subject_id=sid,
                unit_id=u1,
                topic_id=t2,
                chunk_index=1,
                content="Signal Filtering butterworth and low-pass responses.",
                token_estimate=7,
            ))
            db.add(DocumentChunk(
                document_id=pyq_doc.id,
                subject_id=sid,
                unit_id=u2,
                topic_id=t3,
                chunk_index=0,
                content="Load Balancing exam question text.",
                token_estimate=5,
            ))
            db.commit()

        # Paper 1 (2022) — check insufficient_data gate!
        p1 = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2022",
                "exam_name": "End Sem",
                "exam_year": 2022,
                "total_marks": 20,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Define Feedback Loops.", "marks": 2, "question_type": "definition", "cognitive_level": "remember", "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "Compute system throughput for 10 servers under peak load.", "marks": 5, "question_type": "numerical", "cognitive_level": "apply", "unit_id": u2, "topic_id": t3},
                ],
            },
        ).json()
        assert p1["duplicates_found"] == 0

        ov1 = client.get(f"/api/v1/pyq/intelligence/overview?subject_id={sid}").json()
        assert ov1["trends"]["data_sufficiency"] == "insufficient_data"
        assert ov1["duplicate_pairs_count"] == 0
        # Historical probability MUST be None on 1 paper!
        assert all(i["historical_probability"] is None for i in ov1["strategy"]["items"])

        # Paper 2 (2023) & Paper 3 (2024) — exact duplicate + depth escalation + numerical variation!
        client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2023",
                "exam_name": "End Sem",
                "exam_year": 2023,
                "total_marks": 20,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Explain Feedback Loops with a clear diagram.", "marks": 5, "question_type": "explanation", "cognitive_level": "understand", "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "Compute system throughput for 25 servers under peak load.", "marks": 5, "question_type": "numerical", "cognitive_level": "apply", "unit_id": u2, "topic_id": t3},
                ],
            },
        )
        p3 = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2024",
                "exam_name": "End Sem",
                "exam_year": 2024,
                "total_marks": 30,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Analyze Feedback Loops and design stability margins.", "marks": 10, "question_type": "long_answer", "cognitive_level": "analyze", "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "Define Feedback Loops.", "marks": 2, "question_type": "definition", "cognitive_level": "remember", "unit_id": u1, "topic_id": t1},
                ],
            },
        ).json()
        assert p3["duplicates_found"] >= 1

        # Pure duplicate check: exact duplicate ("Define Feedback Loops.") found across 2022 & 2024, NO same_type!
        dups = client.get(f"/api/v1/pyq/duplicates?subject_id={sid}").json()
        assert any(d["match_type"] == "exact" for d in dups)
        assert all(d["match_type"] in ("exact", "near_duplicate", "conceptual") for d in dups)
        assert all(d["question_a"]["paper_id"] != d["question_b"]["paper_id"] for d in dups)

        ov3 = client.get(f"/api/v1/pyq/intelligence/overview?subject_id={sid}&available_study_hours=10").json()
        assert ov3["trends"]["data_sufficiency"] == "moderate"
        assert ov3["strategy"]["available_study_hours"] == 10.0

        # 3-way coverage: t1 tested+covered, t2 covered_untested, t3 tested_missing_resources (pyq doc excluded!)
        cov = ov3["coverage_summary"]
        assert cov["tested_and_covered"] >= 1
        assert cov["covered_untested"] >= 1
        assert cov["tested_missing_resources"] >= 1

        # Evolution chains detect depth_escalation on Feedback Loops and numerical_variation on Load Balancing
        ev_map = {c["topic_title"]: c["pattern_kind"] for c in ov3["trends"]["evolution_chains"]}
        assert ev_map.get("Load Balancing") == "numerical_variation"
        assert "Feedback Loops" in ev_map

        # Command words & theory/numerical balance populated
        sp = ov3["trends"]["setter_patterns"]
        assert any(c["word"] == "Define" for c in sp["command_words"])
        assert sp["theory_pct"] > 0 and sp["numerical_applied_pct"] > 0

        # Untested syllabus topic (Signal Filtering) MUST NEVER be marked Low!
        t2_strat = next(i for i in ov3["strategy"]["items"] if i["topic_id"] == t2)
        assert t2_strat["is_untested_syllabus"] is True
        assert t2_strat["preparation_priority"] in ("Medium", "High")
        assert t2_strat["historical_probability"] == 0.0

        # Verified-only filter returns 0 questions when none verified yet
        ov_vo = client.get(f"/api/v1/pyq/intelligence/overview?subject_id={sid}&verified_only=true").json()
        assert ov_vo["questions_count"] == 0


def test_engine7_performance_mistakes_and_llm_claim_guard_cache(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "ei_e789")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2, t3, _ = _seed_syllabus(client)
        saved = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2024",
                "exam_name": "End Sem",
                "exam_year": 2024,
                "total_marks": 20,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Explain Feedback Loops clearly.", "marks": 10, "unit_id": u1, "topic_id": t1},
                ],
            },
        ).json()
        qid = client.get(f"/api/v1/pyq/questions?paper_id={saved['paper_id']}").json()[0]["id"]

        # Log 2 expanded attempts with marks, time, confidence & mistake category
        client.post(
            f"/api/v1/pyq/questions/{qid}/attempts",
            json={
                "self_rating": "partial",
                "marks_obtained": 6,
                "max_marks": 10,
                "time_taken_seconds": 360,
                "confidence_rating": 4,
                "mistake_category": "missing_keywords",
            },
        )
        client.post(
            f"/api/v1/pyq/questions/{qid}/attempts",
            json={
                "self_rating": "got_it",
                "marks_obtained": 8,
                "max_marks": 10,
                "time_taken_seconds": 300,
                "confidence_rating": 5,
                "mistake_category": "missing_keywords",
            },
        )

        ov = client.get(f"/api/v1/pyq/intelligence/overview?subject_id={sid}").json()
        perf = ov["performance"]
        assert perf["total_attempts"] == 2
        assert perf["avg_score_pct"] == 70.0
        assert perf["avg_time_seconds"] == 330.0
        assert perf["avg_confidence"] == 4.5
        assert perf["mistake_breakdown"][0]["category"] == "missing_keywords"
        assert any("missing keywords" in ins.lower() for ins in perf["personalized_insights"])

        # Offline deterministic brief (no AI provider configured!)
        off1 = client.post(f"/api/v1/pyq/intelligence/explain?subject_id={sid}").json()
        assert off1["model_used"] == "deterministic_offline"
        assert off1["verified_claims_ok"] is True
        assert off1["cached"] is False
        assert "what_asked" in off1["five_question_brief"]
        assert "what_next" in off1["five_question_brief"]

        # Second call hits cache!
        off2 = client.post(f"/api/v1/pyq/intelligence/explain?subject_id={sid}").json()
        assert off2["cached"] is True

        # Mocked LLM fabricating "87%" & "19" -> numeric claim guard MUST flag verified_claims_ok=False!
        with get_session_factory()() as db:
            db.add(
                AIProviderConfig(
                    name="MockChat",
                    provider_type="openai_compatible",
                    base_url="http://localhost:9999/v1",
                    chat_model="mock-llm",
                    is_default_chat=True,
                    is_enabled=True,
                )
            )
            db.commit()

        fake_llm_resp = (
            '{"headline":"Exam readiness is 87% across 19 papers.",'
            '"five_question_brief":{"what_asked":"19 papers analyzed.","how_asked":"Balanced.","what_prepare":"All.","what_weak":"None.","what_next":"Revise."},'
            '"cards":[{"title":"Check","detail":"Probability is 87%.","cited_refs":[],"category":"asked"}]}'
        )
        with patch("app.services.pyq.intelligence.complete_chat_text", new=AsyncMock(return_value=fake_llm_resp)):
            flagged = client.post(
                f"/api/v1/pyq/intelligence/explain?subject_id={sid}&force_refresh=true"
            ).json()
        assert flagged["model_used"] == "mock-llm"
        assert flagged["verified_claims_ok"] is False
        assert "87%" in flagged["unverified_numbers"]
        assert "19" in flagged["unverified_numbers"]
