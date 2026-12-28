"""Tests for the student-first PYQ Exam Coach & 1-Minute Game Plan."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database.session import get_session_factory
from app.main import create_app
from app.models.academic import Subject
from app.models.chat import AIProviderConfig
from app.models.document import Document, DocumentChunk


def _make_app(tmp_path: Path, name: str):
    settings = Settings(data_dir=tmp_path / name, auto_seed_local_embeddings=False)
    return create_app(settings_override=settings, use_keyring=False)


def _seed_subject(client: TestClient, days_ahead: int = 5):
    sid = client.post("/api/v1/subjects", json={"name": "Control Systems"}).json()["id"]
    with get_session_factory()() as db:
        s = db.query(Subject).filter(Subject.id == sid).first()
        s.exam_date = (date.today() + timedelta(days=days_ahead)).isoformat()
        db.commit()
    u1 = client.post(f"/api/v1/subjects/{sid}/units", json={"unit_number": 1, "title": "Foundations"}).json()["id"]
    u2 = client.post(f"/api/v1/subjects/{sid}/units", json={"unit_number": 2, "title": "Stability"}).json()["id"]
    t1 = client.post(f"/api/v1/units/{u1}/topics", json={"title": "Transfer Functions"}).json()["id"]
    t2 = client.post(f"/api/v1/units/{u2}/topics", json={"title": "Bode Plots"}).json()["id"]
    t3 = client.post(f"/api/v1/units/{u2}/topics", json={"title": "Nyquist Criterion"}).json()["id"]
    return sid, u1, u2, t1, t2, t3


def test_coach_single_paper_mode_safe_gate_and_game_plan(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "coach_single")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2, t3 = _seed_subject(client, days_ahead=4)

        # Add notes for t1 only (excluding PYQ/syllabus!)
        with get_session_factory()() as db:
            doc = Document(
                subject_id=sid,
                original_filename="u1_notes.pdf",
                stored_path="uploads/n/u1.pdf",
                mime_type="application/pdf",
                file_ext="pdf",
                file_size=500,
                sha256_hash="coach_notes_1",
                category="notes",
                status="completed",
                page_count=1,
            )
            db.add(doc)
            db.flush()
            for idx in range(4):
                db.add(
                    DocumentChunk(
                        document_id=doc.id,
                        subject_id=sid,
                        unit_id=u1,
                        topic_id=t1,
                        chunk_index=idx,
                        content=f"Transfer Functions detailed notes section {idx}.",
                        token_estimate=8,
                    )
                )
            db.commit()

        # Commit ONLY 1 paper (180 min, 50M, optional instruction!)
        saved = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "End Sem 2025",
                "exam_name": "End Sem",
                "exam_year": 2025,
                "total_marks": 50,
                "duration_minutes": 180,
                "instructions": "Solve any four questions from Section B.",
                "parser_used": "manual",
                "questions": [
                    {"question_number": "Q1", "question_text": "Define Transfer Functions.", "marks": 10, "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "Explain Bode Plots briefly.", "marks": 10, "unit_id": u2, "topic_id": t2},
                    {"question_number": "Q3", "question_text": "Unmapped misc prompt?", "marks": None},
                ],
            },
        ).json()

        coach = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert coach["summary"]["single_paper_mode"] is True
        assert coach["summary"]["repeats_count"] == 0
        assert coach["summary"]["repetition_note"] is not None

        # Must Master works on 1 paper! Already Safe MUST stay EMPTY (no attempts yet!)
        assert len(coach["start_here"]["must_master"]) >= 1
        assert coach["start_here"]["already_safe"] == []
        mm_t1 = next(x for x in coach["start_here"]["must_master"] if x["topic_id"] == t1)
        assert mm_t1["notes_quality"] == "available"
        assert any("Exam in 4 days" in r for r in mm_t1["reasons"])
        assert any("Notes available" in r for r in mm_t1["reasons"])

        # Blind spot includes untested Nyquist Criterion (missing notes)
        assert any(x["topic_id"] == t3 and x["is_untested_syllabus"] for x in coach["start_here"]["blind_spots"])

        # Where the Marks Live uses honest wording + optional-choice & mapping caveats
        ml = coach["marks_live"]
        assert "approximately" in ml["headline"].lower()
        assert "across 1 uploaded paper" in ml["headline"].lower()
        assert ml["has_optional_choice"] is True
        assert ml["choice_note"] is not None
        assert ml["unmapped_questions_count"] == 1

        # Zero fabricated examiner warnings on 1 single-topic paper
        assert coach["examiner_warnings"] == []

        # Coaching locked until >= 3 attempts; time budget target computed from 180/50!
        assert coach["coaching"]["coaching_unlocked"] is False
        assert coach["coaching"]["time_budget"]["has_paper_timing"] is True
        assert coach["coaching"]["time_budget"]["raw_minutes_per_mark"] == 3.6
        assert coach["coaching"]["time_budget"]["recommended_minutes_per_mark"] == 3.4
        assert coach["target_minutes_per_mark_by_paper"][saved["paper_id"]] == 3.6

        # Actionable issues_only queue returns ONLY Q3 (missing marks), NOT clean Q1 & Q2!
        issues = client.get(f"/api/v1/pyq/review-queue?subject_id={sid}&status=issues_only").json()
        assert [i["question_number"] for i in issues] == ["Q3"]

        # 1-Minute Game Plan works offline on 1 paper, and with LLM picks syllabus_inference + checks claims!
        gp_off = client.post(f"/api/v1/pyq/intelligence/game-plan?subject_id={sid}").json()
        assert gp_off["single_paper_mode"] is True
        assert gp_off["model_used"] == "local_coach"
        assert gp_off["verified_claims_ok"] is True

        with get_session_factory()() as db:
            db.add(
                AIProviderConfig(
                    name="MockPlanLLM",
                    provider_type="openai_compatible",
                    base_url="http://localhost:9999/v1",
                    chat_model="plan-llm",
                    is_default_chat=True,
                    is_enabled=True,
                )
            )
            db.commit()

        fake_gp = (
            '{"headline":"Focus on Transfer Functions and Nyquist Criterion tonight.",'
            '"tonight_order":["Revise Transfer Functions","Sketch Bode Plots"],'
            '"important_topics":[{"topic":"Nyquist Criterion","why_it_matters":"Core syllabus stability tool with 91% chance.","source_basis":"syllabus_inference","action_tip":"Learn contour basics."}],'
            '"watch_outs":["Only 1 paper uploaded."]}'
        )
        with patch("app.services.pyq.coach.complete_chat_text", new=AsyncMock(return_value=fake_gp)):
            gp_llm = client.post(f"/api/v1/pyq/intelligence/game-plan?subject_id={sid}&force_refresh=true").json()
        assert gp_llm["important_topics"][0]["source_basis"] == "syllabus_inference"
        assert gp_llm["verified_claims_ok"] is False
        assert "91%" in gp_llm["unverified_numbers"]


def test_coach_safe_gate_pacing_coaching_and_depth_warning(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "coach_multi")
    with TestClient(app) as client:
        sid, u1, u2, t1, t2, t3 = _seed_subject(client)

        p1 = client.post(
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
                    {"question_number": "Q1", "question_text": "Define Transfer Functions.", "marks": 2, "question_type": "definition", "cognitive_level": "remember", "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "State Bode Plots gain margin.", "marks": 5, "question_type": "short_answer", "cognitive_level": "remember", "unit_id": u2, "topic_id": t2},
                ],
            },
        ).json()
        p2 = client.post(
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
                    {"question_number": "Q1", "question_text": "Analyze Transfer Functions and derive step response.", "marks": 10, "question_type": "long_answer", "cognitive_level": "analyze", "unit_id": u1, "topic_id": t1},
                    {"question_number": "Q2", "question_text": "Explain Bode Plots stability.", "marks": 5, "question_type": "explanation", "cognitive_level": "understand", "unit_id": u2, "topic_id": t2},
                ],
            },
        ).json()

        q_t1_list = client.get(f"/api/v1/pyq/questions?subject_id={sid}&topic_id={t1}").json()
        q_t2 = client.get(f"/api/v1/pyq/questions?subject_id={sid}&topic_id={t2}").json()[0]

        # 1 attempt at 100% -> MUST NOT yet be Already Safe! Coaching STILL locked!
        client.post(
            f"/api/v1/pyq/questions/{q_t1_list[0]['id']}/attempts",
            json={"self_rating": "got_it", "marks_obtained": 2, "max_marks": 2, "time_taken_seconds": 360},
        )
        c1 = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert c1["start_here"]["already_safe"] == []
        assert c1["coaching"]["coaching_unlocked"] is False

        # 2nd attempt on t1 at 90% -> NOW t1 earns Already Safe! (still <3 total attempts for coaching)
        client.post(
            f"/api/v1/pyq/questions/{q_t1_list[1]['id']}/attempts",
            json={"self_rating": "got_it", "marks_obtained": 9, "max_marks": 10, "time_taken_seconds": 2400},
        )
        c2 = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert any(x["topic_id"] == t1 for x in c2["start_here"]["already_safe"])
        assert c2["coaching"]["coaching_unlocked"] is False

        # 3rd timed attempt on t2 with missing_keywords -> NOW coaching & pacing unlock!
        client.post(
            f"/api/v1/pyq/questions/{q_t2['id']}/attempts",
            json={"self_rating": "partial", "marks_obtained": 3, "max_marks": 5, "time_taken_seconds": 1500, "mistake_category": "missing_keywords"},
        )
        c3 = client.get(f"/api/v1/pyq/intelligence/coach?subject_id={sid}").json()
        assert c3["coaching"]["coaching_unlocked"] is True
        assert c3["coaching"]["time_budget"]["pacing_unlocked"] is True
        assert c3["coaching"]["time_budget"]["actual_avg_minutes_per_mark"] is not None
        assert c3["coaching"]["time_budget"]["delta_minutes_per_mark"] > 0
        assert c3["coaching"]["mark_leaks"][0]["category"] == "missing_keywords"

        # Evidence-backed depth_escalation warning detected on Transfer Functions with 2 source questions!
        ew = [w for w in c3["examiner_warnings"] if w["kind"] == "depth_escalation" and w["topic_id"] == t1]
        assert len(ew) == 1
        assert len(ew[0]["sources"]) == 2
