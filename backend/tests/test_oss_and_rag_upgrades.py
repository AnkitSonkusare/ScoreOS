from __future__ import annotations

import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.documents import _content_disposition
from app.core.config import Settings
from app.database.fts import build_fts_queries, extract_query_terms
from app.database.session import get_session_factory
from app.document_processing.indexing.indexer import _build_contextual_embed_text
from app.main import create_app
from app.models.document import Document, DocumentChunk
from app.rag.embeddings.client import _normalize_embedding_endpoint
from app.rag.vector_store import QdrantLocalAdapter
from app.services.chat_service import _detect_syllabus_gap


def test_content_disposition_rfc5987_unicode_and_quotes() -> None:
    hdr = _content_disposition('Discrete "Maths" — नोट्स.pdf', attachment=True)
    assert hdr.startswith("attachment; filename=")
    assert "filename*=UTF-8''" in hdr
    assert "%E0%A4%A8%E0%A5%8B%E0%A4%9F%E0%A5%8D%E0%A4%B8.pdf" in hdr
    assert '""' not in hdr


def test_embedding_endpoint_normalization() -> None:
    assert _normalize_embedding_endpoint("https://openrouter.ai/api/v1/chat/completions") == "https://openrouter.ai/api/v1/embeddings"
    assert _normalize_embedding_endpoint("https://api.example.com/v1/models") == "https://api.example.com/v1/embeddings"
    assert _normalize_embedding_endpoint("https://api.example.com/v1/embeddings/") == "https://api.example.com/v1/embeddings"
    assert _normalize_embedding_endpoint("https://api.example.com/v1") == "https://api.example.com/v1/embeddings"


def test_fts5_stopwords_math_normalization_and_two_tier_queries() -> None:
    terms = extract_query_terms("sum rule kya hai |A ∪ B| = |A| + |B|?")
    lower = {t.lower() for t in terms}
    assert "sum" in lower
    assert "rule" in lower
    assert "union" in lower
    assert "kya" not in lower
    assert "hai" not in lower

    strict_q, relaxed_q = build_fts_queries("Explain Pigeonhole Principle in my notes")
    assert " AND " in strict_q
    assert " OR " in relaxed_q
    assert "explain" not in strict_q.lower()
    assert "notes" not in strict_q.lower()


def test_contextual_embed_text_header() -> None:
    doc = Document(
        original_filename="combinatorics.pdf",
        stored_path="uploads/combinatorics.pdf",
        mime_type="application/pdf",
        file_ext="pdf",
        file_size=100,
        sha256_hash="h1",
    )
    chunk = DocumentChunk(
        document_id="d1",
        chunk_index=0,
        page_number=4,
        section_title="Pigeonhole Principle",
        chunk_type="text",
        content="If n+1 pigeons go into n holes...",
    )
    text = _build_contextual_embed_text(doc, chunk, "Discrete Math")
    assert text.startswith("[File: combinatorics.pdf | Subject: Discrete Math | Section: Pigeonhole Principle | Page: 4]\n")
    assert "If n+1 pigeons" in text


def test_from_note_quick_search_content_delete_subject_cleanup_and_syllabus_gap(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "scoreos_oss",
        ocr_engine="auto",
        enable_docling=False,
        auto_seed_local_embeddings=False,
        serve_frontend=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        sub = client.post("/api/v1/subjects", json={"name": "Graph Theory"}).json()
        sid = sub["id"]
        unit = client.post(
            f"/api/v1/subjects/{sid}/units",
            json={"unit_number": 1, "title": "Trees and Spanning"},
        ).json()
        uid = unit["id"]
        topic = client.post(
            f"/api/v1/units/{uid}/topics",
            json={"title": "Dijkstra Shortest Path"},
        ).json()
        tid = topic["id"]

        # Save an AI explanation directly as a note
        saved = client.post(
            "/api/v1/documents/from-note",
            json={
                "title": "Handshaking Lemma Summary",
                "content": "## Handshaking Lemma\n\nThe sum of all vertex degrees equals $2|E|$ (twice the edges).",
                "subject_id": sid,
                "unit_id": uid,
                "topic_id": tid,
            },
        )
        assert saved.status_code == 201
        doc_id = saved.json()["id"]

        for _ in range(40):
            d = client.get(f"/api/v1/documents/{doc_id}").json()
            if d["status"] == "completed":
                break
            time.sleep(0.1)
        assert d["status"] == "completed"

        # Ctrl+K quick search returns FTS5 content_hits inside our saved note
        qs = client.get("/api/v1/search/quick?q=Handshaking")
        assert qs.status_code == 200
        hits = qs.json().get("content_hits", [])
        assert len(hits) >= 1
        assert hits[0]["type"] == "content"
        assert "Handshaking" in hits[0]["title"] or "Handshaking" in (hits[0]["subtitle"] or "")

        # Syllabus-gap detection finds "Dijkstra Shortest Path" in the active subject
        SessionLocal = get_session_factory()
        with SessionLocal() as db:
            gap = _detect_syllabus_gap(
                db,
                subject_id=sid,
                unit_id=None,
                topic_id=None,
                user_text="Can you teach me Dijkstra shortest path algorithm?",
            )
            assert gap is not None
            assert gap["topic_title"] == "Dijkstra Shortest Path"

            no_gap = _detect_syllabus_gap(
                db,
                subject_id=sid,
                unit_id=None,
                topic_id=None,
                user_text="Explain photosynthesis in plants",
            )
            assert no_gap is None

        # Deleting subject clears stale subject/unit/topic references from document_chunks
        del_r = client.delete(f"/api/v1/subjects/{sid}")
        assert del_r.status_code == 204
        with SessionLocal() as db:
            chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == doc_id).all()
            assert len(chunks) >= 1
            for ch in chunks:
                assert ch.subject_id is None
                assert ch.unit_id is None
                assert ch.topic_id is None


def test_qdrant_payload_sync_and_clear(tmp_path: Path) -> None:
    vs = QdrantLocalAdapter(tmp_path / "qdrant_sync")
    vs.initialize()
    try:
        vs.upsert_chunks(
            dimension=4,
            points=[
                {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "vector": [1.0, 0.0, 0.0, 0.0],
                    "payload": {
                        "chunk_id": "11111111-1111-1111-1111-111111111111",
                        "document_id": "doc-a",
                        "subject_id": "sub-1",
                        "unit_id": "unit-1",
                        "topic_id": "topic-1",
                        "filename": "old.pdf",
                    },
                }
            ],
        )
        vs.update_document_payload("doc-a", {"filename": "new.pdf", "subject_id": "sub-2"})
        hits = vs.search(query_vector=[1.0, 0.0, 0.0, 0.0], limit=3, subject_id="sub-2")
        assert len(hits) == 1
        assert hits[0]["payload"]["filename"] == "new.pdf"

        vs.clear_filter_field("subject_id", "sub-2")
        hits_after = vs.search(query_vector=[1.0, 0.0, 0.0, 0.0], limit=3, subject_id="sub-2")
        assert len(hits_after) == 0
        hits_all = vs.search(query_vector=[1.0, 0.0, 0.0, 0.0], limit=3)
        assert len(hits_all) == 1
        assert hits_all[0]["payload"].get("subject_id") is None
    finally:
        vs.close()
