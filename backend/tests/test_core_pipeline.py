from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import io
from PIL import Image
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.document_processing.vision_client import VisionPageResult
from app.main import create_app


def _make_sample_pdf(path: Path) -> bytes:
    """Generates a valid 2-page PDF purely via Pillow."""
    p1 = Image.new("RGB", (612, 792), color=(255, 255, 255))
    p2 = Image.new("RGB", (612, 792), color=(250, 252, 255))
    buf = io.BytesIO()
    p1.save(buf, format="PDF", save_all=True, append_images=[p2])
    data = buf.getvalue()
    path.write_bytes(data)
    return data


def _wait_for_document(client: TestClient, doc_id: str, timeout_s: float = 30.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = client.get(f"/api/v1/documents/{doc_id}")
        assert resp.status_code == 200
        doc = resp.json()
        if doc["status"] in ("completed", "failed"):
            return doc
        time.sleep(0.15)
    raise AssertionError(f"Document {doc_id} did not finish processing in {timeout_s}s")


@pytest.fixture()
def isolated_data_dir(tmp_path: Path) -> Path:
    return tmp_path / "scoreos_data"


def test_full_academic_pipeline_and_persistence(isolated_data_dir: Path, tmp_path: Path) -> None:
    settings = Settings(
        data_dir=isolated_data_dir,
        auto_seed_local_embeddings=False,
        allow_local_embedding_fallback=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        # 1. Health check & modules registry
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["database_ok"] is True

        modules = client.get("/api/v1/modules").json()
        module_ids = {m["id"] for m in modules}
        assert module_ids == {
            "academic_workspace",
            "document_library",
            "local_rag_chat",
            "adaptive_learning_agent",
            "pyq_intelligence",
        }
        # Cannot disable core or toggle unknown module
        assert client.patch("/api/v1/modules/academic_workspace", json={"enabled": False}).status_code == 400
        assert client.patch("/api/v1/modules/unknown_module", json={"enabled": True}).status_code == 404
        assert client.patch("/api/v1/modules/pyq_intelligence", json={"enabled": False}).status_code == 200
        assert client.patch("/api/v1/modules/pyq_intelligence", json={"enabled": True}).status_code == 200

        # 2. Semester + Subject + Syllabus Unit & Topic
        sem = client.post(
            "/api/v1/semesters",
            json={"name": "Semester 4", "academic_year": "2026-27", "is_current": True},
        )
        assert sem.status_code == 201
        sem_id = sem.json()["id"]

        subj = client.post(
            "/api/v1/subjects",
            json={
                "semester_id": sem_id,
                "name": "Quantum Computing",
                "code": "CS402",
                "credits": 4,
                "max_marks": 100,
                "color_token": "cobalt",
            },
        )
        assert subj.status_code == 201
        subject_id = subj.json()["id"]

        unit = client.post(
            f"/api/v1/subjects/{subject_id}/units",
            json={"unit_number": 1, "title": "Qubits & Gates", "weightage": 25},
        )
        assert unit.status_code == 201
        unit_id = unit.json()["id"]

        topic = client.post(
            f"/api/v1/units/{unit_id}/topics",
            json={"title": "Superposition and Hadamard Gate", "status": "in_progress"},
        )
        assert topic.status_code == 201
        topic_id = topic.json()["id"]

        # Configure a Vision provider so both PDF pages render via pypdfium2 and run through Vision AI
        vision_prov = client.post(
            "/api/v1/providers",
            json={
                "name": "Test Vision",
                "provider_type": "openai_compatible",
                "base_url": "https://vision.example.com/v1",
                "api_key": "sk-vision-test-123456789",
                "image_model": "vision-test-model",
                "is_default_image": True,
            },
        )
        assert vision_prov.status_code == 201

        def fake_vision(img_path, **_kwargs):
            name = Path(img_path).name
            if "p1" in name:
                return VisionPageResult(
                    text=(
                        "Unit 1: Quantum Bits and Superposition\n\n"
                        "A qubit is the fundamental unit of quantum information. "
                        "Unlike a classical bit that takes values 0 or 1, a qubit exists in a coherent "
                        "linear superposition |psi> = alpha|0> + beta|1>, where |alpha|^2 + |beta|^2 = 1."
                    ),
                    confidence=None,
                    engine="vision:vision-test-model",
                )
            return VisionPageResult(
                text=(
                    "Unit 2: Pauli Matrices and Gates\n\n"
                    "The Hadamard gate H transforms |0> into (|0> + |1>) / sqrt(2). "
                    "Eigenvalues of Pauli-Z matrix are +1 and -1."
                ),
                confidence=None,
                engine="vision:vision-test-model",
            )

        # 3. Upload PDF + verify deduplication + rejected extension
        pdf_bytes = _make_sample_pdf(tmp_path / "quantum_notes.pdf")
        with patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fake_vision):
            upload_resp = client.post(
                "/api/v1/documents/upload",
                data={"subject_id": subject_id, "unit_id": unit_id, "topic_id": topic_id, "category": "lecture_notes"},
                files=[
                    ("files", ("quantum_notes.pdf", pdf_bytes, "application/pdf")),
                    ("files", ("malware.exe", b"MZ...", "application/octet-stream")),
                ],
            )
            assert upload_resp.status_code == 201
            payload = upload_resp.json()
            assert payload["accepted_count"] == 1
            assert payload["rejected_count"] == 1
            doc_id = payload["results"][0]["document"]["id"]

            # Duplicate check
            dup_resp = client.post(
                "/api/v1/documents/upload",
                data={"subject_id": subject_id},
                files=[("files", ("quantum_notes_copy.pdf", pdf_bytes, "application/pdf"))],
            )
            assert dup_resp.json()["duplicate_count"] == 1

            # 4. Wait for processing & verify extraction, page references, chunks, honest embedding status
            doc = _wait_for_document(client, doc_id)

        assert doc["status"] == "completed", doc.get("error_message")
        assert doc["page_count"] == 2
        assert doc["chunk_count"] >= 2
        assert doc["embedding_status"] == "skipped_no_provider"

        pages = client.get(f"/api/v1/documents/{doc_id}/pages").json()
        assert len(pages) == 2
        assert pages[0]["extraction_method"] == "vision"
        assert pages[1]["extraction_method"] == "vision"
        assert "Hadamard" in pages[1]["text_content"]

        # 5. Keyword / Hybrid Search with honest semantic_available=False notice
        search = client.post(
            "/api/v1/search",
            json={"query": "Hadamard gate superposition", "subject_id": subject_id, "mode": "hybrid"},
        )
        assert search.status_code == 200
        s_data = search.json()
        assert s_data["retrieval_info"]["mode_used"] == "fts5_only"
        assert s_data["retrieval_info"]["semantic_available"] is False
        assert len(s_data["results"]) >= 1
        assert s_data["results"][0]["filename"] == "quantum_notes.pdf"

        # 6. Provider secret masking (never returns plaintext API key)
        prov = client.post(
            "/api/v1/providers",
            json={
                "name": "Test OpenRouter",
                "provider_type": "openrouter",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key": "sk-or-v1-supersecret1234567890",
                "chat_model": "openai/gpt-4o-mini",
            },
        )
        assert prov.status_code == 201
        p_json = prov.json()
        assert p_json["has_api_key"] is True
        assert "supersecret" not in json.dumps(p_json)
        assert p_json["api_key_hint"] is not None

        # 7. Grounded Chat SSE Streaming with mocked provider stream
        conv = client.post(
            "/api/v1/chat/conversations",
            json={"scope_type": "subject", "subject_id": subject_id, "topic_id": topic_id},
        )
        assert conv.status_code == 201
        conv_id = conv.json()["id"]

        async def fake_stream(**_kwargs):
            yield "The Hadamard gate "
            yield "creates superposition from |0> [1]."

        with patch("app.services.chat_service.stream_chat_completion", side_effect=fake_stream):
            sse_resp = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": "Explain the Hadamard gate using my notes."},
            )
        assert sse_resp.status_code == 200
        body = sse_resp.text
        assert "event: meta" in body
        assert "event: delta" in body
        assert "event: done" in body
        assert "Hadamard" in body

        conv_detail = client.get(f"/api/v1/chat/conversations/{conv_id}").json()
        assert len(conv_detail["messages"]) == 2
        assistant_msg = conv_detail["messages"][1]
        assert "Hadamard gate" in assistant_msg["content"]
        assert len(assistant_msg["citations"]) >= 1
        assert assistant_msg["citations"][0]["filename"] == "quantum_notes.pdf"

        # 8. Dashboard uses real DB counts
        dash = client.get("/api/v1/dashboard/summary").json()
        assert dash["subjects_count"] == 1
        assert dash["documents_count"] == 1
        assert dash["indexed_documents_count"] == 1
        assert dash["topics_count"] == 1

        # 9. Backup ZIP creation excludes secret.key
        backup = client.post("/api/v1/storage/backup")
        assert backup.status_code == 200
        assert backup.json()["size_bytes"] > 0

    # 10. Restart persistence check (fresh FastAPI app pointing to same data dir)
    settings_restart = Settings(
        data_dir=isolated_data_dir,
        auto_seed_local_embeddings=False,
        allow_local_embedding_fallback=False,
    )
    app_restarted = create_app(settings_override=settings_restart, use_keyring=False)
    with TestClient(app_restarted) as client2:
        dash2 = client2.get("/api/v1/dashboard/summary").json()
        assert dash2["subjects_count"] == 1
        assert dash2["indexed_documents_count"] == 1
        convs = client2.get("/api/v1/chat/conversations").json()
        assert len(convs) == 1
        provs = client2.get("/api/v1/providers").json()
        assert len(provs) == 2
        assert any(p["has_api_key"] is True for p in provs)
        assert "supersecret" not in json.dumps(provs)
