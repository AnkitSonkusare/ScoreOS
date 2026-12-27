from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database.session import get_session_factory
from app.main import create_app
from app.services.adaptive_service import (
    build_adaptive_context_block,
    detect_implicit_chat_signals,
    upsert_knowledge_gap,
)
from app.services.usage_stats_service import record_usage_event


def _make_client(tmp_path: Path, name: str):
    settings = Settings(data_dir=tmp_path / name, auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)
    return app


def test_detect_implicit_multilingual_signals() -> None:
    hits = detect_implicit_chat_signals(
        "Ye mujhe samajh nahi aaya, ek example do step by step for 5 marks exam answer"
    )
    assert "chat_confusion" in hits
    assert "chat_asks_examples" in hits
    assert "chat_asks_steps" in hits
    assert "chat_asks_exam" in hits

    hits2 = detect_implicit_chat_signals("Summarize in short with a comparison table")
    assert "chat_asks_concise" in hits2
    assert "chat_asks_visual" in hits2


def test_suggest_then_apply_does_not_silently_mutate_profile(tmp_path: Path) -> None:
    app = _make_client(tmp_path, "suggest")
    with TestClient(app) as client:
        subj_resp = client.post("/api/v1/subjects", json={"name": "Quantum Computing"})
        assert subj_resp.status_code == 201
        subj_id = subj_resp.json()["id"]

        ov0 = client.get("/api/v1/adaptive/overview").json()
        assert ov0["profile"]["teaching_style"] == "step_by_step"
        assert ov0["pending_suggestions"] == []

        for _ in range(3):
            r = client.post(
                "/api/v1/adaptive/signals",
                json={"signal_type": "feedback_more_examples", "subject_id": subj_id},
            )
            assert r.status_code == 200
            assert r.json()["recorded"] is True

        ov1 = client.get(f"/api/v1/adaptive/overview?subject_id={subj_id}").json()
        # Must NOT have silently mutated global profile!
        assert ov1["profile"]["teaching_style"] == "step_by_step"
        assert len(ov1["pending_suggestions"]) >= 1
        sug = next(s for s in ov1["pending_suggestions"] if s["suggested_value"] == "examples_first")
        assert sug["evidence_count"] >= 3

        app_r = client.post(f"/api/v1/adaptive/suggestions/{sug['id']}/apply")
        assert app_r.status_code == 200
        assert app_r.json()["status"] == "applied"

        ov2 = client.get(f"/api/v1/adaptive/overview?subject_id={subj_id}").json()
        assert "style=examples_first" in ov2["prompt_preview"]


def test_knowledge_gaps_dedup_escalate_resolve_and_reset(tmp_path: Path) -> None:
    app = _make_client(tmp_path, "gaps")
    with TestClient(app) as client:
        subj_id = client.post("/api/v1/subjects", json={"name": "Linear Algebra"}).json()["id"]

        manual = client.post(
            "/api/v1/adaptive/gaps",
            json={"concept": "Eigenvalues", "subject_id": subj_id, "severity": "low"},
        )
        assert manual.status_code == 201
        manual_id = manual.json()["id"]

        with get_session_factory()() as db:
            for _ in range(4):
                upsert_knowledge_gap(
                    db,
                    concept="Singular Value Decomposition",
                    subject_id=subj_id,
                    source="chat_confusion",
                    severity="low",
                )

        gaps = client.get(f"/api/v1/adaptive/gaps?subject_id={subj_id}").json()
        svd = next(g for g in gaps if g["concept"] == "Singular Value Decomposition")
        assert svd["hit_count"] == 4
        assert svd["severity"] == "high"

        res = client.patch(f"/api/v1/adaptive/gaps/{svd['id']}", json={"status": "resolved"})
        assert res.status_code == 200
        assert res.json()["status"] == "resolved"
        assert res.json()["resolved_at"] is not None

        rst = client.post("/api/v1/adaptive/reset", json={"include_manual_gaps": False})
        assert rst.status_code == 200
        remaining = client.get(f"/api/v1/adaptive/gaps?subject_id={subj_id}").json()
        assert len(remaining) == 1
        assert remaining[0]["id"] == manual_id


def test_adaptive_prompt_block_exam_urgency_and_language_separation(tmp_path: Path) -> None:
    app = _make_client(tmp_path, "prompt")
    with TestClient(app) as client:
        soon = (date.today() + timedelta(days=4)).isoformat()
        subj_resp = client.post(
            "/api/v1/subjects",
            json={"name": "Discrete Math", "max_marks": 100, "target_marks": 85, "exam_date": soon},
        )
        assert subj_resp.status_code == 201
        subj_id = subj_resp.json()["id"]

        client.patch(
            "/api/v1/adaptive/profile",
            json={
                "preferred_language": "Hinglish",
                "english_proficiency": "comfortable",
                "existing_knowledge_level": "strong",
                "auto_exam_urgency": True,
            },
        )
        with get_session_factory()() as db:
            upsert_knowledge_gap(
                db,
                concept="Generating Functions",
                subject_id=subj_id,
                source="chat_confusion",
            )
            block, meta = build_adaptive_context_block(db, subject_id=subj_id)

        assert "lang=Hinglish" in block
        assert "full rigor" in block
        assert "HIGH URGENCY" in block
        assert "Generating Functions" in block
        assert meta["effective_language"] == "Hinglish"


def test_usage_stats_exact_estimated_and_reset(tmp_path: Path) -> None:
    app = _make_client(tmp_path, "stats")
    with TestClient(app) as client:
        subj_id = client.post("/api/v1/subjects", json={"name": "Physics"}).json()["id"]

        with get_session_factory()() as db:
            record_usage_event(
                db,
                purpose="chat",
                provider_name="OpenRouter",
                model="demo-model",
                subject_id=subj_id,
                input_tokens=300,
                output_tokens=200,
                total_tokens=500,
                tokens_estimated=False,
                duration_ms=1400,
            )
            record_usage_event(
                db,
                purpose="vision_page",
                provider_name="Local",
                model="qwen-vl",
                is_local=True,
                subject_id=subj_id,
                input_tokens=400,
                output_tokens=150,
                total_tokens=550,
                tokens_estimated=True,
                duration_ms=4000,
            )

        stats = client.get("/api/v1/stats/usage?days=30").json()
        assert stats["total_tokens"] == 1050
        assert stats["input_tokens"] == 700
        assert stats["output_tokens"] == 350
        assert stats["exact_token_calls"] == 1
        assert stats["estimated_token_calls"] == 1
        assert len(stats["recent_history"]) == 2
        assert any(s["subject_name"] == "Physics" and s["total_tokens"] == 1050 for s in stats["by_subject"])

        rst = client.post("/api/v1/stats/reset")
        assert rst.status_code == 200
        assert rst.json()["deleted_events"] == 2

        stats2 = client.get("/api/v1/stats/usage?days=30").json()
        assert stats2["total_tokens"] == 0
        assert stats2["recent_history"] == []


def test_rag_scoped_intents_and_choice_resolution(tmp_path: Path) -> None:
    from app.models.chat import Conversation, Message
    from app.models.document import Document, DocumentChunk
    from app.services.chat_service import (
        _build_contextual_retrieval_query,
        _classify_study_intent,
    )
    from app.rag.retrievers.hybrid import fetch_scoped_study_chunks

    assert _classify_study_intent("Start") == "start_overview"
    assert _classify_study_intent("Give most important numerical") == "numerical"
    assert _classify_study_intent("next") == "continue_next"
    assert _classify_study_intent("How to bake chocolate cake?") is None

    app = _make_client(tmp_path, "rag_intents")
    with TestClient(app) as client:
        subj_id = client.post("/api/v1/subjects", json={"name": "Quantum"}).json()["id"]
        with get_session_factory()() as db:
            doc = Document(
                subject_id=subj_id,
                original_filename="notes.pdf",
                stored_path="uploads/notes.pdf",
                mime_type="application/pdf",
                file_ext="pdf",
                file_size=1234,
                sha256_hash="abc123",
                category="lecture_notes",
                status="completed",
                page_count=3,
            )
            db.add(doc)
            db.flush()
            db.add_all([
                DocumentChunk(
                    document_id=doc.id,
                    subject_id=subj_id,
                    page_number=1,
                    chunk_index=0,
                    section_title="Intro",
                    content="Quantum mechanics describes microscopic particles and wave-particle duality.",
                ),
                DocumentChunk(
                    document_id=doc.id,
                    subject_id=subj_id,
                    page_number=2,
                    chunk_index=1,
                    section_title="de-Broglie Example",
                    content="Example: Calculate wavelength of an electron. $$\\lambda = \\frac{h}{mv}$$ Given m = 9.1e-31 kg.",
                ),
                DocumentChunk(
                    document_id=doc.id,
                    subject_id=subj_id,
                    page_number=3,
                    chunk_index=2,
                    section_title="Uncertainty",
                    content="Heisenberg uncertainty principle states position and momentum cannot both be exact.",
                ),
            ])
            conv = Conversation(title="Unit 1", scope_type="subject", subject_id=subj_id)
            db.add(conv)
            db.flush()
            db.add(Message(conversation_id=conv.id, role="assistant", content="Pick a topic:\n1. de-Broglie Wavelength\n2. Heisenberg Principle"))
            u_choice = Message(conversation_id=conv.id, role="user", content="1")
            db.add(u_choice)
            db.commit()

            # Bare choice '1' resolves from last assistant menu
            q_choice = _build_contextual_retrieval_query(
                db, conversation_id=conv.id, exclude_message_id=u_choice.id, user_text="1", scope_label="Quantum"
            )
            assert "de-Broglie Wavelength" in q_choice

            # Numerical intent picks page 2 math/example chunk FIRST
            num_hits = fetch_scoped_study_chunks(db, intent="numerical", top_k=2, subject_id=subj_id)
            assert num_hits[0].page_number == 2

            # Sequential continue after page 2 jumps straight to page 3
            seq_hits = fetch_scoped_study_chunks(
                db, intent="continue_next", top_k=2, subject_id=subj_id, after_pages_by_doc={doc.id: 2}
            )
            assert len(seq_hits) == 1 and seq_hits[0].page_number == 3


def test_context_assembler_compacts_and_deduplicates() -> None:
    from app.rag.context.assembler import assemble_context
    from app.schemas.rag import RetrievedChunkOut

    text_a = "Quantum superposition describes a linear combination of basis states in Hilbert space with normalized complex amplitudes."
    chunks = [
        RetrievedChunkOut(
            chunk_id="c1",
            document_id="d1",
            filename="quantum.pdf",
            page_number=2,
            section_title="Superposition",
            chunk_type="text",
            content=f"{text_a}\n\n\n\nExtra    spaces   here.",
            excerpt=text_a,
            score=0.95,
            source_type="hybrid",
        ),
        RetrievedChunkOut(
            chunk_id="c2",
            document_id="d1",
            filename="quantum.pdf",
            page_number=2,
            section_title="Superposition",
            chunk_type="text",
            content=f"{text_a}\n\n\nExtra spaces here.",
            excerpt=text_a,
            score=0.90,
            source_type="hybrid",
        ),
    ]
    res = assemble_context(chunks, token_budget=2200)
    # Near-duplicate chunk must be dropped to save input tokens
    assert len(res.selected_chunks) == 1
    assert "[1] quantum.pdf p.2 (Superposition)" in res.formatted_context
    assert "\n\n\n" not in res.formatted_context
