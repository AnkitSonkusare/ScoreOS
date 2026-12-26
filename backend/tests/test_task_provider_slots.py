from __future__ import annotations

import asyncio
import io
import json
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import docx
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.core.secrets import SecretStore
from app.database.session import get_session_factory
from app.document_processing.chunking.semantic_chunker import ChunkDraft
from app.document_processing.indexing.indexer import embed_document_chunks, replace_extracted_content
from app.document_processing.parsers.base import ParsedDocument, ParsedPage
from app.document_processing.vision_client import VisionPageResult
from app.main import create_app
from app.models.document import Document
from app.rag.embeddings.client import EmbeddingError
from app.rag.vector_store import QdrantLocalAdapter


def _tiny_png() -> bytes:
    img = Image.new("RGB", (16, 16), color=(240, 240, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_blank_pdf_bytes(num_pages: int) -> bytes:
    imgs = [Image.new("RGB", (400, 300), color=(255, 255, 255)) for _ in range(num_pages)]
    buf = io.BytesIO()
    imgs[0].save(buf, format="PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


def _make_text_pdf_bytes(text: str) -> bytes:
    """Minimal valid 1-page PDF containing selectable embedded text (zero external deps)."""
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def _wait_for_doc(client: TestClient, doc_id: str, timeout_s: float = 20.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        d = client.get(f"/api/v1/documents/{doc_id}").json()
        if d["status"] in ("completed", "failed"):
            return d
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for {doc_id}")


def test_three_independent_provider_slots_and_image_routing(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "scoreos_slots",
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        # 1. Create 3 independent providers (text, vision/image, embedding)
        p_text = client.post(
            "/api/v1/providers",
            json={
                "name": "Text Provider",
                "provider_type": "openai_compatible",
                "base_url": "https://text.example.com/v1",
                "api_key": "sk-text-111111",
                "chat_model": "text-model-v1",
            },
        )
        p_img = client.post(
            "/api/v1/providers",
            json={
                "name": "Vision Provider",
                "provider_type": "openai_compatible",
                "base_url": "https://vision.example.com/v1",
                "api_key": "sk-img-222222",
                "image_model": "vision-model-v2",
            },
        )
        p_emb = client.post(
            "/api/v1/providers",
            json={
                "name": "Embedding Provider",
                "provider_type": "openrouter",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key": "sk-emb-444444",
                "embedding_model": "vendor/embed-v4",
            },
        )
        assert p_text.status_code == 201
        assert p_img.status_code == 201
        assert p_emb.status_code == 201

        id_text = p_text.json()["id"]
        id_img = p_img.json()["id"]
        id_emb = p_emb.json()["id"]

        # Cannot assign a role whose model is not configured on that provider
        bad = client.post(f"/api/v1/providers/{id_text}/set-default", json={"role": "image"})
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "missing_image_model"

        for pid, role in (
            (id_text, "chat"),
            (id_img, "image"),
            (id_emb, "embedding"),
        ):
            r = client.post(f"/api/v1/providers/{pid}/set-default", json={"role": role})
            assert r.status_code == 200

        routing = client.get("/api/v1/providers/routing")
        assert routing.status_code == 200
        data = routing.json()
        assert set(["text", "image", "embedding"]).issubset(data.keys())
        assert "ocr" not in data

        assert data["text"]["provider_id"] == id_text
        assert data["text"]["model"] == "text-model-v1"
        assert data["text"]["status"] == "configured"

        assert data["image"]["provider_id"] == id_img
        assert data["image"]["model"] == "vision-model-v2"
        assert data["image"]["status"] == "configured"

        assert data["embedding"]["provider_id"] == id_emb
        assert data["embedding"]["model"] == "vendor/embed-v4"
        assert data["embedding"]["status"] == "configured"

        # 2. Verify chat routes text-only turns to Text provider, image turns to Vision provider
        conv_id = client.post("/api/v1/chat/conversations", json={"title": "Slot Routing Test"}).json()["id"]
        seen_calls: list[dict[str, str]] = []

        async def fake_stream(**kwargs):
            seen_calls.append({"base_url": kwargs["base_url"], "model": kwargs["model"]})
            yield "ok"

        with patch("app.services.chat_service.stream_chat_completion", side_effect=fake_stream):
            text_sse = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": "Explain permutations"},
            )
            assert text_sse.status_code == 200
            assert '"slot": "text"' in text_sse.text
            assert '"model": "text-model-v1"' in text_sse.text

            img_sse = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": "Read this diagram"},
                files=[("files", ("diagram.png", _tiny_png(), "image/png"))],
            )
            assert img_sse.status_code == 200
            assert '"slot": "image"' in img_sse.text
            assert '"model": "vision-model-v2"' in img_sse.text

        assert seen_calls == [
            {"base_url": "https://text.example.com/v1", "model": "text-model-v1"},
            {"base_url": "https://vision.example.com/v1", "model": "vision-model-v2"},
        ]

        # 3. Verify remote embedding failure falls back cleanly when allow_local_fallback=True
        factory = get_session_factory()
        vector_store: QdrantLocalAdapter = app.state.ctx.vector_store
        secret_store: SecretStore = app.state.ctx.secret_store
        with factory() as db:
            doc = Document(
                original_filename="fallback_notes.txt",
                stored_path="uploads/fallback_notes.txt",
                file_ext="txt",
                mime_type="text/plain",
                file_size=40,
                sha256_hash="0" * 64,
                category="lecture_notes",
                status="indexing",
            )
            db.add(doc)
            db.commit()
            db.refresh(doc)

            parsed = ParsedDocument(
                pages=[
                    ParsedPage(
                        page_number=1,
                        text_content="Eigenvalues and eigenvectors of matrices.",
                        extraction_method="plain_text",
                    )
                ],
                assets=[],
            )
            chunks = [
                ChunkDraft(
                    page_number=1,
                    chunk_index=0,
                    section_title="Linear Algebra",
                    chunk_type="text",
                    content="Eigenvalues and eigenvectors of matrices.",
                    token_estimate=8,
                )
            ]
            replace_extracted_content(db, doc, parsed, chunks, vector_store=vector_store)

            with patch(
                "app.document_processing.indexing.indexer.embed_texts",
                new=AsyncMock(side_effect=EmbeddingError("HTTP 400: DEGRADED function")),
            ):
                st_off, warn_off = asyncio.run(
                    embed_document_chunks(
                        db,
                        doc,
                        vector_store=vector_store,
                        secret_store=secret_store,
                        fastembed_cache_dir=settings.indexes_dir / "models" / "fastembed",
                        allow_local_fallback=False,
                    )
                )
                assert st_off == "failed"
                assert "DEGRADED" in (warn_off or "")

            if data["local_embedding_cached"]:
                with patch(
                    "app.document_processing.indexing.indexer.embed_texts",
                    new=AsyncMock(side_effect=EmbeddingError("HTTP 400: DEGRADED function")),
                ):
                    st_fb, warn_fb = asyncio.run(
                        embed_document_chunks(
                            db,
                            doc,
                            vector_store=vector_store,
                            secret_store=secret_store,
                            fastembed_cache_dir=settings.indexes_dir / "models" / "fastembed",
                            allow_local_fallback=True,
                        )
                    )
                    assert st_fb == "completed"
                    assert "fell back to local" in (warn_fb or "").lower()
                    assert json.loads(json.dumps(doc.embedding_status)) == "completed"


def test_blank_pdf_fails_honestly_when_vision_returns_503(tmp_path: Path) -> None:
    pdf_bytes = _make_blank_pdf_bytes(3)
    settings = Settings(
        data_dir=tmp_path / "scoreos_cloud_vision",
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        prov = client.post(
            "/api/v1/providers",
            json={
                "name": "Cloud Vision Test",
                "provider_type": "nvidia_nim",
                "base_url": "https://integrate.api.nvidia.com/v1",
                "api_key": "nvapi-test-key",
                "image_model": "test/vision-model",
                "is_default_image": True,
            },
        )
        assert prov.status_code == 201

        calls: list[str] = []

        def fake_cloud_503(_img_path, **kwargs):
            calls.append(kwargs["model"])
            return VisionPageResult(
                text="",
                engine=f"vision:{kwargs['model']}",
                warning="Vision AI returned HTTP 503: content safety screening is temporarily unavailable",
            )

        with patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fake_cloud_503):
            up = client.post(
                "/api/v1/documents/upload",
                data={"category": "handwritten_notes"},
                files=[("files", ("scanned_3p.pdf", pdf_bytes, "application/pdf"))],
            )
            assert up.status_code == 201
            doc_id = up.json()["results"][0]["document"]["id"]
            final_doc = _wait_for_doc(client, doc_id)

        assert len(calls) == 2
        assert final_doc["status"] == "failed"
        assert "HTTP 503" in (final_doc["error_message"] or "")


def test_text_fallback_when_vision_unconfigured_or_unavailable(tmp_path: Path) -> None:
    """Any PDF/DOCX/PPTX/CSV extracts embedded text automatically if Vision is missing or fails."""
    pdf_bytes = _make_text_pdf_bytes("Theorem: Eigenvalues satisfy det(A - lambda I) = 0.")

    docx_buf = io.BytesIO()
    d = docx.Document()
    d.add_heading("Combinatorics", level=1)
    d.add_paragraph("Pigeonhole Principle notes for discrete math.")
    d.save(docx_buf)

    pptx_buf = io.BytesIO()
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Graphs"
    s.placeholders[1].text = "BFS and DFS graph traversals."
    prs.save(pptx_buf)

    csv_bytes = b"Topic,Marks\nSets,10\nGraphs,15\n"

    # Case A: NO Vision model configured at all
    settings_a = Settings(
        data_dir=tmp_path / "scoreos_no_vision",
        auto_seed_local_embeddings=False,
    )
    app_a = create_app(settings_override=settings_a, use_keyring=False)
    with TestClient(app_a) as client:
        up = client.post(
            "/api/v1/documents/upload",
            data={"category": "lecture_notes"},
            files=[
                ("files", ("eigen.pdf", pdf_bytes, "application/pdf")),
                ("files", ("combo.docx", docx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
                ("files", ("graphs.pptx", pptx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")),
                ("files", ("marks.csv", csv_bytes, "text/csv")),
            ],
        )
        assert up.status_code == 201
        expected = {
            "eigen.pdf": ("pdf_text", "Eigenvalues"),
            "combo.docx": ("docx", "Pigeonhole"),
            "graphs.pptx": ("pptx", "BFS"),
            "marks.csv": ("spreadsheet", "Graphs"),
        }
        for item in up.json()["results"]:
            doc = _wait_for_doc(client, item["document"]["id"])
            assert doc["status"] == "completed", f"{doc['original_filename']} failed: {doc['error_message']}"
            assert doc["chunk_count"] >= 1
            pages = client.get(f"/api/v1/documents/{doc['id']}/pages").json()
            exp_method, exp_kw = expected[doc["original_filename"]]
            assert pages[0]["extraction_method"] == exp_method
            assert exp_kw in pages[0]["text_content"]

    # Case B: Vision IS configured, but returns HTTP 503 — must fall back to embedded text cleanly!
    settings_b = Settings(
        data_dir=tmp_path / "scoreos_vision_503_fallback",
        auto_seed_local_embeddings=False,
    )
    app_b = create_app(settings_override=settings_b, use_keyring=False)
    with TestClient(app_b) as client:
        client.post(
            "/api/v1/providers",
            json={
                "name": "Flaky Vision",
                "provider_type": "openai_compatible",
                "base_url": "https://vision.example.com/v1",
                "api_key": "sk-flaky-1234",
                "image_model": "flaky-vision",
                "is_default_image": True,
            },
        )

        def fail_vision(_img_path, **_kwargs):
            return VisionPageResult(
                text="",
                engine="vision:flaky-vision",
                warning="Vision AI returned HTTP 503: unavailable",
            )

        with patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fail_vision):
            up = client.post(
                "/api/v1/documents/upload",
                data={"category": "lecture_notes"},
                files=[
                    ("files", ("eigen.pdf", pdf_bytes, "application/pdf")),
                    ("files", ("combo.docx", docx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
                    ("files", ("graphs.pptx", pptx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")),
                    ("files", ("marks.csv", csv_bytes, "text/csv")),
                ],
            )
            assert up.status_code == 201
            expected = {
                "eigen.pdf": ("pdf_text", "Eigenvalues"),
                "combo.docx": ("docx", "Pigeonhole"),
                "graphs.pptx": ("pptx", "BFS"),
                "marks.csv": ("spreadsheet", "Graphs"),
            }
            for item in up.json()["results"]:
                doc = _wait_for_doc(client, item["document"]["id"])
                assert doc["status"] == "completed", f"{doc['original_filename']} failed: {doc['error_message']}"
                assert doc["chunk_count"] >= 1
                pages = client.get(f"/api/v1/documents/{doc['id']}/pages").json()
                exp_method, exp_kw = expected[doc["original_filename"]]
                assert pages[0]["extraction_method"] == exp_method
                assert exp_kw in pages[0]["text_content"]


def test_universal_vision_for_all_resource_types(tmp_path: Path) -> None:
    pdf_bytes = _make_blank_pdf_bytes(2)

    docx_buf = io.BytesIO()
    d = docx.Document()
    d.add_heading("Combinatorics", level=1)
    d.add_paragraph("Pigeonhole Principle notes.")
    d.save(docx_buf)

    pptx_buf = io.BytesIO()
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Graphs"
    s.placeholders[1].text = "BFS and DFS traversals."
    prs.save(pptx_buf)

    txt_bytes = b"Linear algebra eigenvalues and eigenvectors."
    csv_bytes = b"Topic,Marks\nSets,10\nGraphs,15\n"

    settings = Settings(
        data_dir=tmp_path / "scoreos_all_vision",
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        prov = client.post(
            "/api/v1/providers",
            json={
                "name": "Vision All",
                "provider_type": "openai_compatible",
                "base_url": "https://vision.example.com/v1",
                "api_key": "fake-key-12345",
                "image_model": "vision-all-model",
                "is_default_image": True,
            },
        )
        assert prov.status_code == 201

        vision_calls: list[str] = []

        def fake_vision(img_path, **_kwargs):
            vision_calls.append(Path(img_path).name)
            return VisionPageResult(
                text=f"Vision read from {Path(img_path).name}",
                engine="vision:vision-all-model",
            )

        with patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fake_vision):
            up = client.post(
                "/api/v1/documents/upload",
                data={"category": "lecture_notes"},
                files=[
                    ("files", ("two_page.pdf", pdf_bytes, "application/pdf")),
                    ("files", ("notes.docx", docx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
                    ("files", ("deck.pptx", pptx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")),
                    ("files", ("plain.txt", txt_bytes, "text/plain")),
                    ("files", ("marks.csv", csv_bytes, "text/csv")),
                ],
            )
            assert up.status_code == 201
            doc_ids = [r["document"]["id"] for r in up.json()["results"]]
            assert len(doc_ids) == 5

            for did in doc_ids:
                doc = _wait_for_doc(client, did)
                assert doc["status"] == "completed", doc.get("error_message")
                pages = client.get(f"/api/v1/documents/{did}/pages").json()
                if doc["original_filename"] in ("plain.txt", "notes.md"):
                    assert all(p["extraction_method"] == "plain_text" for p in pages), (did, pages)
                    assert "eigenvalues" in pages[0]["text_content"]
                else:
                    assert all(p["extraction_method"] == "vision" for p in pages), (did, pages)
                    assert all("Vision read from" in p["text_content"] for p in pages)
                    assert all(p["preview_url"] for p in pages)

        # 2 PDF pages + 1 DOCX + 1 PPTX + 1 CSV = 5 Vision calls (plain.txt extracted directly)
        assert len(vision_calls) == 5, vision_calls
