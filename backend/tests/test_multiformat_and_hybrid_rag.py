from __future__ import annotations

import io
import sys
import time
from pathlib import Path
from unittest.mock import patch

import docx
import openpyxl
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.main import create_app
from app.rag.embeddings.client import EmbeddingResult


def _wait_doc(client: TestClient, doc_id: str, timeout_s: float = 12.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        d = client.get(f"/api/v1/documents/{doc_id}").json()
        if d["status"] in ("completed", "failed"):
            return d
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for {doc_id}")


def test_multiformat_parsers_and_hybrid_qdrant_retrieval(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(data_dir=data_dir, ocr_engine="none", enable_docling=False)
    app = create_app(settings_override=settings, use_keyring=False)

    # Build real DOCX
    docx_buf = io.BytesIO()
    d = docx.Document()
    d.add_heading("Deadlocks Overview", level=1)
    d.add_paragraph("Coffman conditions: mutual exclusion, hold and wait, no preemption, circular wait.")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Strategy"
    tbl.cell(0, 1).text = "Approach"
    tbl.cell(1, 0).text = "Banker Algorithm"
    tbl.cell(1, 1).text = "Avoidance"
    d.save(docx_buf)

    # Build real PPTX
    pptx_buf = io.BytesIO()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Virtual Memory"
    slide.placeholders[1].text = "Paging divides logical memory into fixed-size pages and physical memory into frames."
    prs.save(pptx_buf)

    # Build real XLSX
    xlsx_buf = io.BytesIO()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Algorithms"
    ws.append(["Algorithm", "Complexity"])
    ws.append(["Dijkstra", "O((V+E) log V)"])
    wb.save(xlsx_buf)

    # Build real PNG image
    img_buf = io.BytesIO()
    Image.new("RGB", (120, 80), color=(240, 245, 255)).save(img_buf, format="PNG")

    md_bytes = b"# Scheduling\n\nRound robin assigns a fixed time quantum to every process.\n"
    csv_bytes = b"Topic,Weight\nPaging,20\nScheduling,15\n"

    with TestClient(app) as client:
        # Configure a provider WITH embedding model so we can verify real Qdrant upsert + RRF search
        client.post(
            "/api/v1/providers",
            json={
                "name": "Local Embed Test",
                "provider_type": "ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "embedding_model": "nomic-embed-text",
                "is_default_embedding": True,
                "is_local": True,
            },
        )

        async def fake_embed(**kwargs):
            texts = kwargs["texts"]
            # Deterministic 4-dim unit-ish embeddings correlated with keywords
            vecs = []
            for t in texts:
                tl = t.lower()
                vecs.append([
                    1.0 if ("deadlock" in tl or "coffman" in tl or "banker" in tl) else 0.05,
                    1.0 if ("virtual" in tl or "paging" in tl or "frame" in tl) else 0.05,
                    1.0 if ("dijkstra" in tl or "complexity" in tl) else 0.05,
                    1.0 if ("round robin" in tl or "quantum" in tl) else 0.05,
                ])
            return EmbeddingResult(vectors=vecs, dimension=4, model="nomic-embed-text")

        with patch("app.document_processing.indexing.indexer.embed_texts", side_effect=fake_embed), patch(
            "app.rag.retrievers.hybrid.embed_texts", side_effect=fake_embed
        ):
            subj = client.post("/api/v1/subjects", json={"name": "Operating Systems", "code": "CS301"}).json()
            upload = client.post(
                "/api/v1/documents/upload",
                data={"subject_id": subj["id"]},
                files=[
                    ("files", ("deadlocks.docx", docx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
                    ("files", ("memory.pptx", pptx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")),
                    ("files", ("algos.xlsx", xlsx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                    ("files", ("diagram.png", img_buf.getvalue(), "image/png")),
                    ("files", ("scheduling.md", md_bytes, "text/markdown")),
                    ("files", ("weights.csv", csv_bytes, "text/csv")),
                ],
            )
            assert upload.status_code == 201
            assert upload.json()["accepted_count"] == 6

            for item in upload.json()["results"]:
                doc = _wait_doc(client, item["document"]["id"])
                if doc["original_filename"] == "diagram.png":
                    # Images require Vision AI when no Vision model or local OCR is configured
                    assert doc["status"] == "failed"
                    assert "vision model configured" in (doc["error_message"] or "").lower()
                else:
                    assert doc["status"] == "completed", f"{doc['original_filename']} failed: {doc['error_message']}"

            # Verify hybrid FTS5 + Qdrant RRF retrieval fuses both keyword and vector hits
            sr = client.post(
                "/api/v1/search",
                json={"query": "Coffman deadlock banker avoidance", "subject_id": subj["id"], "mode": "hybrid"},
            )
            assert sr.status_code == 200
            data = sr.json()
            assert data["retrieval_info"]["semantic_available"] is True
            assert data["retrieval_info"]["mode_used"] == "hybrid"
            assert data["results"][0]["filename"] == "deadlocks.docx"
            assert data["results"][0]["source_type"] == "hybrid"

            # Verify pure semantic hit works even when phrasing doesn't match tokens directly
            sem_only = client.post(
                "/api/v1/search",
                json={"query": "paging", "subject_id": subj["id"], "mode": "semantic"},
            ).json()
            assert sem_only["retrieval_info"]["mode_used"] == "vector_only"
            assert any(r["filename"] == "memory.pptx" for r in sem_only["results"])

            # Verify integrity check endpoint
            integ = client.post("/api/v1/storage/integrity-check").json()
            assert integ["ok"] is True

            # Verify storage stats reflect real indexed chunks
            stats = client.get("/api/v1/storage/stats").json()
            assert stats["documents_count"] == 6
            assert stats["embedded_chunks_count"] > 0
            assert stats["total_bytes"] > 0
