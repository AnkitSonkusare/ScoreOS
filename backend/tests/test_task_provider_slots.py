from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.core.secrets import SecretStore
from app.database.session import get_session_factory
from app.document_processing.chunking.semantic_chunker import ChunkDraft
from app.document_processing.indexing.indexer import embed_document_chunks, replace_extracted_content
from app.document_processing.ocr.provider import OCRResult
from app.document_processing.parsers.base import ParsedDocument, ParsedPage
from app.main import create_app
from app.models.document import Document
from app.rag.embeddings.client import EmbeddingError
from app.rag.vector_store import QdrantLocalAdapter


def _tiny_png() -> bytes:
    img = Image.new("RGB", (16, 16), color=(240, 240, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_four_independent_provider_slots_and_image_routing(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "scoreos_slots",
        ocr_engine="auto",
        enable_docling=False,
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        # 1. Create 4 completely separate providers (one per task slot)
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
        p_ocr = client.post(
            "/api/v1/providers",
            json={
                "name": "OCR Provider",
                "provider_type": "openai_compatible",
                "base_url": "https://ocr.example.com/v1",
                "api_key": "sk-ocr-333333",
                "ocr_model": "ocr-model-v3",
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
        assert p_ocr.status_code == 201
        assert p_emb.status_code == 201

        id_text = p_text.json()["id"]
        id_img = p_img.json()["id"]
        id_ocr = p_ocr.json()["id"]
        id_emb = p_emb.json()["id"]

        # Cannot assign a role whose model is not configured on that provider
        bad = client.post(f"/api/v1/providers/{id_text}/set-default", json={"role": "ocr"})
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "missing_ocr_model"

        # Explicitly set each of the 4 independent defaults
        for pid, role in (
            (id_text, "chat"),
            (id_img, "image"),
            (id_ocr, "ocr"),
            (id_emb, "embedding"),
        ):
            r = client.post(f"/api/v1/providers/{pid}/set-default", json={"role": role})
            assert r.status_code == 200

        # Verify GET /api/v1/providers/routing exposes exact 4-slot assignment
        routing = client.get("/api/v1/providers/routing")
        assert routing.status_code == 200
        data = routing.json()
        assert data["text"]["provider_id"] == id_text
        assert data["text"]["model"] == "text-model-v1"
        assert data["text"]["status"] == "configured"

        assert data["image"]["provider_id"] == id_img
        assert data["image"]["model"] == "vision-model-v2"
        assert data["image"]["status"] == "configured"

        assert data["ocr"]["status"] == "unconfigured"
        assert "Disabled" in (data["ocr"]["fallback_label"] or "")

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

        # 3. Verify remote embedding failure falls back cleanly to cached local FastEmbed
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
                        extraction_method="native",
                    )
                ],
                assets=[],
                ocr_used=False,
                ocr_engine="none",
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

            # With allow_local_fallback=False, remote failure stays failed (honest)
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

            # With allow_local_fallback=True (if local cache present), seamlessly falls back offline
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


def _make_pdf_bytes(num_pages: int) -> bytes:
    imgs = [Image.new("RGB", (400, 300), color=(255, 255, 255)) for _ in range(num_pages)]
    buf = io.BytesIO()
    imgs[0].save(buf, format="PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


def test_ingest_and_reprocess_use_cloud_ocr_with_no_local_fallback(tmp_path: Path) -> None:
    import time

    pdf_bytes = _make_pdf_bytes(3)

    settings = Settings(
        data_dir=tmp_path / "scoreos_cloud_ocr",
        ocr_engine="auto",
        ocr_allow_local_fallback=False,
        enable_docling=False,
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

        routing = client.get("/api/v1/providers/routing").json()
        assert routing["image"]["status"] == "configured"
        assert routing["image"]["model"] == "test/vision-model"
        assert routing["ocr"]["status"] == "unconfigured"
        assert routing["local_ocr_engine"] == "disabled"

        calls: list[str] = []

        def fake_cloud_503(_img_path, **kwargs):
            calls.append(kwargs["model"])
            return OCRResult(
                text="",
                confidence=None,
                engine=f"vision:{kwargs['model']}",
                available=True,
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

            deadline = time.time() + 15.0
            final_doc = None
            while time.time() < deadline:
                d = client.get(f"/api/v1/documents/{doc_id}").json()
                if d["status"] in ("completed", "failed"):
                    final_doc = d
                    break
                time.sleep(0.15)

        assert final_doc is not None
        # Normal ingest MUST invoke cloud OCR, stop after 2 strikes (not 3), and NEVER fall back to local rapidocr
        assert len(calls) == 2
        assert final_doc["status"] == "failed"
        assert final_doc["ocr_engine"] != "rapidocr"
        assert "HTTP 503" in (final_doc["error_message"] or "")
        assert "vision model failed" in (final_doc["error_message"] or "").lower()


def test_upload_ocr_only_skips_chunking_and_embeddings(tmp_path: Path) -> None:
    import time

    pdf_bytes = _make_pdf_bytes(1)

    settings = Settings(
        data_dir=tmp_path / "scoreos_ocr_only",
        ocr_engine="auto",
        ocr_allow_local_fallback=False,
        enable_docling=False,
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        prov = client.post(
            "/api/v1/providers",
            json={
                "name": "Ollama Test",
                "provider_type": "ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "image_model": "qwen3-vl:4b",
                "is_default_image": True,
                "is_local": True,
            },
        )
        assert prov.status_code == 201

        def fake_vision_ok(_img_path, **kwargs):
            assert kwargs["timeout_seconds"] >= 240
            return OCRResult(
                text="# Combinatorics\n\nSum Rule: $m + n$ ways.",
                confidence=None,
                engine=f"vision:{kwargs['model']}",
                available=True,
            )

        with patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fake_vision_ok):
            up = client.post(
                "/api/v1/documents/upload",
                data={"category": "handwritten_notes", "ocr_only": "true"},
                files=[("files", ("math_p1.pdf", pdf_bytes, "application/pdf"))],
            )
            assert up.status_code == 201
            doc_id = up.json()["results"][0]["document"]["id"]

            deadline = time.time() + 15.0
            final_doc = None
            while time.time() < deadline:
                d = client.get(f"/api/v1/documents/{doc_id}").json()
                if d["status"] in ("completed", "failed"):
                    final_doc = d
                    break
                time.sleep(0.15)

        assert final_doc is not None
        assert final_doc["status"] == "completed", final_doc.get("error_message")
        assert final_doc["ocr_used"] is True
        assert final_doc["ocr_engine"] == "vision:qwen3-vl:4b"
        assert final_doc["chunk_count"] == 0
        assert final_doc["embedding_status"] == "skipped_ocr_only"

        pages = client.get(f"/api/v1/documents/{doc_id}/pages").json()
        assert len(pages) == 1
        assert "Sum Rule" in pages[0]["text_content"]
        chunks = client.get(f"/api/v1/documents/{doc_id}/chunks").json()
        assert chunks == []


def test_universal_vision_for_all_resource_types(tmp_path: Path) -> None:
    import time
    import docx
    from pptx import Presentation

    # Build multi-page PDF, DOCX, PPTX, TXT, CSV — EVERY page of EVERY resource MUST go to Vision AI
    pdf_bytes = _make_pdf_bytes(2)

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
        ocr_engine="auto",
        ocr_allow_local_fallback=False,
        enable_docling=False,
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
            return OCRResult(
                text=f"Vision read from {Path(img_path).name}",
                confidence=None,
                engine="vision:vision-all-model",
                available=True,
            )

        with patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fake_vision):
            up = client.post(
                "/api/v1/documents/upload",
                data={"category": "lecture_notes", "ocr_only": "true"},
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

            deadline = time.time() + 20.0
            for did in doc_ids:
                while time.time() < deadline:
                    doc = client.get(f"/api/v1/documents/{did}").json()
                    if doc["status"] in ("completed", "failed"):
                        assert doc["status"] == "completed", doc.get("error_message")
                        pages = client.get(f"/api/v1/documents/{did}/pages").json()
                        if doc["original_filename"] in ("plain.txt", "notes.md"):
                            # Pure text/markdown extracts directly without wasting Vision API calls
                            assert all(p["extraction_method"] == "plain_text" for p in pages), (did, pages)
                            assert "eigenvalues" in pages[0]["text_content"]
                        else:
                            assert all(p["extraction_method"] == "vision" for p in pages), (did, pages)
                            assert all("Vision read from" in p["text_content"] for p in pages)
                            assert all(p["preview_url"] for p in pages)
                        break
                    time.sleep(0.15)
                else:
                    raise AssertionError(f"Timed out waiting for {did}")

        # 2 PDF pages + 1 DOCX + 1 PPTX + 1 CSV = 5 Vision calls (plain.txt extracted directly)
        assert len(vision_calls) == 5, vision_calls



