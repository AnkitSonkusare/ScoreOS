"""Verification matrix across all 7 data conditions + full ScoreOS learning loop.

Scenarios tested:
1. 1 paper, no practice         -> single-paper mode, coaching locked, 0 repeats
2. 1 paper, practice attempts   -> personal coaching & mark-leak insights unlock
3. 2 papers                     -> cross-paper duplicates & comparisons unlock
4. 5+ papers                    -> strong data sufficiency & accurate frequency math
5. Missing syllabus             -> zero fabricated blind spots, honest message
6. No uploaded notes            -> resource gaps clearly identified (`missing`)
7. Incomplete extraction        -> limitations & actionable warnings surfaced
8. Full Learning Loop           -> Analyze -> Learn (RAG notes) -> Practice -> Evaluate
                                   -> Remember (Mistake Memory + Gap) -> Adapt (Study Plan shifts!)
"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database.session import get_session_factory
from app.main import create_app
from app.models.document import Document, DocumentChunk, DocumentPage


def _make_app(tmp_path: Path, name: str):
    settings = Settings(data_dir=tmp_path / name, auto_seed_local_embeddings=False)
    return create_app(settings_override=settings, use_keyring=False)


def _setup_subject_with_syllabus(client: TestClient, name: str = "General Subject"):
    sid = client.post("/api/v1/subjects", json={"name": name}).json()["id"]
    u1 = client.post(f"/api/v1/subjects/{sid}/units", json={"unit_number": 1, "title": "Unit Alpha"}).json()["id"]
    u2 = client.post(f"/api/v1/subjects/{sid}/units", json={"unit_number": 2, "title": "Unit Beta"}).json()["id"]
    t1 = client.post(f"/api/v1/units/{u1}/topics", json={"title": "Topic One"}).json()["id"]
    t2 = client.post(f"/api/v1/units/{u2}/topics", json={"title": "Topic Two"}).json()["id"]
    return sid, u1, u2, t1, t2


def test_condition_1_and_2_single_paper_without_and_with_practice(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "cond_1_2")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2 = _setup_subject_with_syllabus(client)
        saved = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "Mid Sem 2025",
                "exam_name": "Mid Sem",
                "exam_year": 2025,
                "total_marks": 20,
                "duration_minutes": 60,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Explain Topic One.", "marks": 10, "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "Explain Topic Two.", "marks": 10, "unit_id": u2, "topic_id": t2},
                ],
            },
        ).json()

        # Condition 1: 1 paper, NO practice
        c1 = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert c1["summary"]["single_paper_mode"] is True
        assert c1["summary"]["repeats_count"] == 0
        assert c1["coaching"]["coaching_unlocked"] is False
        assert c1["start_here"]["already_safe"] == []
        assert len(c1["start_here"]["must_master"]) == 2

        # Condition 2: 1 paper, 3 practice attempts -> coaching unlocks!
        qs = client.get(f"/api/v1/pyq/questions?paper_id={saved['paper_id']}").json()
        for idx, q in enumerate([qs[0], qs[1], qs[0]]):
            client.post(
                f"/api/v1/pyq/questions/{q['id']}/attempts",
                json={
                    "self_rating": "partial" if idx < 2 else "got_it",
                    "marks_obtained": 6 if idx < 2 else 9,
                    "max_marks": 10,
                    "time_taken_seconds": 1800,
                    "mistake_category": "incomplete_answer" if idx < 2 else None,
                },
            )
        c2 = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert c2["summary"]["single_paper_mode"] is True
        assert c2["coaching"]["coaching_unlocked"] is True
        assert c2["coaching"]["time_budget"]["pacing_unlocked"] is True
        assert c2["coaching"]["mark_leaks"][0]["category"] == "incomplete_answer"


def test_condition_3_and_4_two_papers_and_five_plus_papers(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "cond_3_4")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2 = _setup_subject_with_syllabus(client)

        def _add_paper(year: int, q1_text: str):
            client.post(
                "/api/v1/pyq/import/commit",
                json={
                    "subject_id": sid,
                    "title": f"End Sem {year}",
                    "exam_name": "End Sem",
                    "exam_year": year,
                    "total_marks": 20,
                    "duration_minutes": 60,
                    "parser_used": "manual",
                    "questions": [
                        {"question_number": "Q1", "question_text": q1_text, "marks": 10, "unit_id": u1, "topic_id": t1},
                        {"question_number": "Q2", "question_text": f"Discuss Topic Two application variant {year}.", "marks": 10, "unit_id": u2, "topic_id": t2},
                    ],
                },
            )

        _add_paper(2021, "Explain Topic One with a clear labeled diagram.")
        _add_paper(2022, "Explain Topic One with a clear labeled diagram.")

        # Condition 3: 2 papers -> cross-paper comparison & repeat detection unlock!
        c2 = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert c2["summary"]["single_paper_mode"] is False
        assert c2["summary"]["repeats_count"] >= 1
        ov2 = client.get(f"/api/v1/pyq/intelligence/overview?subject_id={sid}").json()
        assert ov2["trends"]["data_sufficiency"] == "limited"

        # Condition 4: 5 papers -> strong data sufficiency & exact 5/5 appearance count!
        _add_paper(2023, "Analyze Topic One across edge cases.")
        _add_paper(2024, "Derive Topic One properties.")
        _add_paper(2025, "Compare Topic One methods.")

        c5 = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert c5["summary"]["papers_count"] == 5
        t1_rec = next(x for x in c5["start_here"]["must_master"] if x["topic_id"] == t1)
        assert t1_rec["papers_seen"] == 5
        assert t1_rec["papers_analyzed"] == 5
        assert any("5 of 5 papers" in r for r in t1_rec["reasons"])
        ov5 = client.get(f"/api/v1/pyq/intelligence/overview?subject_id={sid}").json()
        assert ov5["trends"]["data_sufficiency"] == "strong"


def test_condition_5_missing_syllabus_no_fabricated_blind_spots(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "cond_5")
    with TestClient(app) as client:
        sid = client.post("/api/v1/subjects", json={"name": "No Syllabus Subject"}).json()["id"]
        client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "Mid Sem 2025",
                "exam_name": "Mid Sem",
                "exam_year": 2025,
                "total_marks": 20,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Describe the core concept clearly.", "marks": 10},
                    {"question_number": "Q2", "question_text": "Apply the core concept to a problem.", "marks": 10},
                ],
            },
        )
        c = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert c["start_here"]["blind_spots"] == []
        assert c["start_here"]["must_master"] == []
        assert c["start_here"]["already_safe"] == []
        assert c["marks_live"]["units"] == []
        assert c["marks_live"]["unmapped_questions_count"] == 2
        assert "Map questions to syllabus units" in c["marks_live"]["headline"]


def test_condition_6_and_7_no_notes_and_incomplete_extraction(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "cond_6_7")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2 = _setup_subject_with_syllabus(client)
        with get_session_factory()() as db:
            doc = Document(
                subject_id=sid,
                original_filename="partial_paper.pdf",
                stored_path="uploads/p/partial.pdf",
                mime_type="application/pdf",
                file_ext="pdf",
                file_size=500,
                sha256_hash="partial_sha_1",
                category="pyq",
                status="completed",
                page_count=2,
            )
            db.add(doc)
            db.flush()
            db.add(DocumentPage(document_id=doc.id, page_number=1, text_content="Q1. Explain Topic One." * 8, extraction_method="vision"))
            db.add(DocumentPage(document_id=doc.id, page_number=2, text_content="Q2. Full second page with Topic Two question details." * 8, extraction_method="vision"))
            db.commit()
            doc_id = doc.id

        # Only page 1 extracted (20M out of 50M), missing exam year, missing notes!
        client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "document_id": doc_id,
                "title": "End Sem",
                "exam_name": "End Sem",
                "exam_year": None,
                "total_marks": 50,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "page_number": 1, "question_text": "Explain Topic One thoroughly.", "marks": 20, "unit_id": u1, "topic_id": t1},
                ],
            },
        )
        c = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()

        # Condition 6: No uploaded notes -> resource gaps clearly identified!
        t1_rec = next(x for x in c["start_here"]["must_master"] if x["topic_id"] == t1)
        assert t1_rec["notes_quality"] == "missing"
        assert any("No study notes" in r for r in t1_rec["reasons"])
        u1_ml = next(u for u in c["marks_live"]["units"] if u["unit_id"] == u1)
        assert u1_ml["notes_quality"] == "missing"

        # Condition 7: Incomplete extraction -> paper-level warnings clearly separate & surfaced!
        paper_warns = [w for w in c["data_warnings"] if w["fix_kind"] == "edit_paper"]
        codes = {w["code"] for w in paper_warns}
        assert "missing_exam_year" in codes
        assert "incomplete_paper" in codes


def test_full_scoreos_learning_loop_adapts_study_plan(tmp_path: Path) -> None:
    """Analyze -> Learn (notes searchable by topic) -> Practice -> Evaluate -> Remember -> Adapt."""
    app = _make_app(tmp_path, "learning_loop")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2 = _setup_subject_with_syllabus(client, "Loop Subject")

        # Seed study note chunks scoped to Topic One (used by RAG when clicking Study in AI Chat!)
        with get_session_factory()() as db:
            notes = Document(
                subject_id=sid,
                original_filename="topic_one_notes.md",
                stored_path="uploads/l/t1.md",
                mime_type="text/markdown",
                file_ext="md",
                file_size=400,
                sha256_hash="loop_notes_1",
                category="lecture_notes",
                status="completed",
                page_count=1,
            )
            db.add(notes)
            db.flush()
            for i in range(3):
                db.add(
                    DocumentChunk(
                        document_id=notes.id,
                        subject_id=sid,
                        unit_id=u1,
                        topic_id=t1,
                        chunk_index=i,
                        content=f"Topic One key principle explanation part {i}.",
                        token_estimate=8,
                    )
                )
            db.commit()

        client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2024",
                "exam_name": "End Sem",
                "exam_year": 2024,
                "total_marks": 20,
                "duration_minutes": 60,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Explain Topic One.", "marks": 10, "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "Explain Topic Two.", "marks": 10, "unit_id": u2, "topic_id": t2},
                ],
            },
        )
        client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2025",
                "exam_name": "End Sem",
                "exam_year": 2025,
                "total_marks": 20,
                "duration_minutes": 60,
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Apply Topic One.", "marks": 10, "unit_id": u1, "topic_id": t1},
                ],
            },
        )

        # 1. ANALYZE: Both topics start in Must Master; Topic One has notes ready!
        before = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert any(x["topic_id"] == t1 and x["notes_quality"] == "available" for x in before["start_here"]["must_master"])
        assert before["start_here"]["already_safe"] == []

        # 2. PRACTICE + EVALUATE: Student practices Topic Two and misses twice (with conceptual mistake)
        q_t2 = client.get(f"/api/v1/pyq/questions?subject_id={sid}&topic_id={t2}").json()[0]
        client.post(
            f"/api/v1/pyq/questions/{q_t2['id']}/attempts",
            json={"self_rating": "missed", "marks_obtained": 2, "max_marks": 10, "time_taken_seconds": 1500, "mistake_category": "conceptual"},
        )
        client.post(
            f"/api/v1/pyq/questions/{q_t2['id']}/attempts",
            json={"self_rating": "missed", "marks_obtained": 3, "max_marks": 10, "time_taken_seconds": 1400, "mistake_category": "conceptual"},
        )

        # 3. REMEMBER: KnowledgeGap created for Topic Two!
        gaps = client.get(f"/api/v1/adaptive/gaps?subject_id={sid}").json()
        assert any("Topic Two" in g["concept"] for g in gaps)

        # 4. PRACTICE + MASTER Topic One (2 strong attempts, no open gap!)
        q_t1_list = client.get(f"/api/v1/pyq/questions?subject_id={sid}&topic_id={t1}").json()
        for q in q_t1_list:
            client.post(
                f"/api/v1/pyq/questions/{q['id']}/attempts",
                json={"self_rating": "got_it", "marks_obtained": 9, "max_marks": 10, "time_taken_seconds": 1200},
            )

        # 5. ADAPT: Study Plan MUST move Topic One -> Already Safe, keep Topic Two #1 Must Master,
        #           and unlock Coaching with conceptual mistake advice!
        after = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert any(x["topic_id"] == t1 for x in after["start_here"]["already_safe"])
        assert not any(x["topic_id"] == t1 for x in after["start_here"]["must_master"])
        assert after["start_here"]["must_master"][0]["topic_id"] == t2
        assert after["start_here"]["must_master"][0]["has_open_gap"] is True
        assert after["coaching"]["coaching_unlocked"] is True
        assert after["coaching"]["mark_leaks"][0]["category"] == "conceptual"
        assert "Topic Two" in after["coaching"]["mark_leaks"][0]["affected_topics"]
