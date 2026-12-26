from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.rag.embeddings.local_embedder import is_fastembed_available


def _wait_for_doc(client: TestClient, doc_id: str, timeout_s: float = 45.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        res = client.get(f"/api/v1/documents/{doc_id}")
        assert res.status_code == 200
        data = res.json()
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(0.3)
    raise AssertionError(f"Document {doc_id} did not finish processing within {timeout_s}s")


@pytest.mark.skipif(
    not is_fastembed_available(),
    reason="Optional local package (fastembed) not installed.",
)
def test_real_fastembed_hybrid_rag_with_direct_text_fallback(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        auto_seed_local_embeddings=True,
    )
    app = create_app(settings_override=settings, use_keyring=False)
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        assert health["vector_store_status"] == "ready"

        providers = client.get("/api/v1/providers").json()
        local_prov = next((p for p in providers if p["provider_type"] == "local_fastembed"), None)
        assert local_prov is not None
        assert local_prov["is_default_embedding"] is True

        subj = client.post("/api/v1/subjects", json={"name": "Discrete Math"}).json()
        u1 = client.post(
            f"/api/v1/subjects/{subj['id']}/units",
            json={"unit_number": 1, "title": "Combinatorics"},
        ).json()
        u2 = client.post(
            f"/api/v1/subjects/{subj['id']}/units",
            json={"unit_number": 2, "title": "Graph Theory"},
        ).json()

        txt_bytes = (
            b"Combinatorics Permutations Notes\n\n"
            b"Two particular books never sit together.\n"
            b"Total arrangements equal (n-2) times (n-1) factorial.\n"
        )
        up = client.post(
            "/api/v1/documents/upload",
            data={
                "subject_id": subj["id"],
                "unit_id": u1["id"],
                "category": "lecture_notes",
            },
            files=[("files", ("combinatorics.txt", txt_bytes, "text/plain"))],
        )
        assert up.status_code == 201
        doc_id = up.json()["results"][0]["document"]["id"]
        doc = _wait_for_doc(client, doc_id, timeout_s=90.0)
        assert doc["status"] == "completed", doc
        assert doc["chunk_count"] >= 1
        assert doc["embedding_status"] == "completed", doc

        hit_u1 = client.post(
            "/api/v1/search",
            json={
                "query": "arrangements books never together",
                "subject_id": subj["id"],
                "unit_id": u1["id"],
                "mode": "hybrid",
                "top_k": 5,
            },
        )
        assert hit_u1.status_code == 200
        payload = hit_u1.json()
        assert payload["retrieval_info"]["semantic_available"] is True
        assert payload["retrieval_info"]["mode_used"] in ("hybrid", "vector_only")
        assert len(payload["results"]) >= 1
        assert payload["results"][0]["vector_score"] is not None
        assert payload["results"][0]["unit_id"] == u1["id"]

        hit_u2 = client.post(
            "/api/v1/search",
            json={
                "query": "arrangements books never together",
                "subject_id": subj["id"],
                "unit_id": u2["id"],
                "mode": "hybrid",
                "top_k": 5,
            },
        )
        assert hit_u2.status_code == 200
        assert len(hit_u2.json()["results"]) == 0
