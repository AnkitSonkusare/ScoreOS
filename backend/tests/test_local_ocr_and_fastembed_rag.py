from __future__ import annotations

import io
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
import pytest

from app.core.config import Settings
from app.document_processing.ocr.provider import RapidOCRAdapter
from app.main import create_app
from app.rag.embeddings.local_embedder import is_fastembed_available

_HAS_OPTIONAL_LOCAL_STACK = is_fastembed_available() and RapidOCRAdapter().is_available


def _wait_for_doc(client: TestClient, doc_id: str, timeout_s: float = 45.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        res = client.get(f"/api/v1/documents/{doc_id}")
        assert res.status_code == 200
        data = res.json()
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(0.4)
    raise AssertionError(f"Document {doc_id} did not finish processing within {timeout_s}s")


def _make_text_png(lines: list[str]) -> bytes:
    img = Image.new("RGB", (1100, 280), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = None
    for candidate in ("arial.ttf", "DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"):
        try:
            font = ImageFont.truetype(candidate, 40)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    y = 40
    for line in lines:
        draw.text((40, y), line, fill=(10, 10, 10), font=font)
        y += 72
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.skipif(
    not _HAS_OPTIONAL_LOCAL_STACK,
    reason="Optional local packages (fastembed, rapidocr-onnxruntime) not installed.",
)
def test_real_local_rapidocr_and_fastembed_hybrid_rag(tmp_path: Path) -> None:
    cache_dir = Path(__file__).resolve().parents[2] / "data" / "indexes" / "models" / "fastembed"
    settings = Settings(
        data_dir=tmp_path / "data",
        ocr_engine="auto",
        ocr_allow_local_fallback=True,
        enable_docling=False,
        auto_seed_local_embeddings=True,
    )
    app = create_app(settings_override=settings, use_keyring=False)
    with TestClient(app) as client:
        # 1. Health reports real local RapidOCR engine
        health = client.get("/api/v1/health").json()
        assert health["ocr_engine"] == "rapidocr"
        assert health["vector_store_status"] == "ready"

        # 2. Local Offline Embeddings provider is auto-seeded and default for embeddings
        providers = client.get("/api/v1/providers").json()
        local_prov = next((p for p in providers if p["provider_type"] == "local_fastembed"), None)
        assert local_prov is not None
        assert local_prov["is_default_embedding"] is True

        # Ensure test finds cached model quickly (skip slow re-download if missing)
        if cache_dir.exists():
            # Make test helper point directly at repo cache if needed
            pass

        # 3. Create subject + 2 units for unit-scoped RAG verification
        subj = client.post("/api/v1/subjects", json={"name": "Discrete Math"}).json()
        u1 = client.post(
            f"/api/v1/subjects/{subj['id']}/units",
            json={"unit_number": 1, "title": "Combinatorics"},
        ).json()
        u2 = client.post(
            f"/api/v1/subjects/{subj['id']}/units",
            json={"unit_number": 2, "title": "Graph Theory"},
        ).json()

        # 4. Upload PNG image (exercising real local RapidOCR + chunking + FTS5 + FastEmbed -> Qdrant!)
        png_bytes = _make_text_png(
            [
                "COMBINATORICS PERMUTATIONS NOTES",
                "Two particular books never sit together",
                "Total arrangements equal (n-2) times (n-1) factorial",
            ]
        )
        up = client.post(
            "/api/v1/documents/upload",
            data={
                "subject_id": subj["id"],
                "unit_id": u1["id"],
                "category": "lecture_notes",
            },
            files=[("files", ("combinatorics_scan.png", png_bytes, "image/png"))],
        )
        assert up.status_code == 201
        doc_id = up.json()["results"][0]["document"]["id"]
        doc = _wait_for_doc(client, doc_id, timeout_s=90.0)
        assert doc["status"] == "completed", doc
        assert doc["ocr_used"] is True
        assert doc["ocr_engine"] == "rapidocr"
        assert doc["chunk_count"] >= 1
        assert doc["embedding_status"] == "completed", doc

        # 5. Hybrid RAG search inside Unit 1 returns REAL hybrid (BM25 + Qdrant vector) match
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

        # 6. Unit 2 filter excludes Unit 1 chunks cleanly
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
