from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ai.providers.openai_compat import normalize_base_url
from app.core.config import Settings
from app.database.session import get_session_factory
from app.main import create_app
from app.models.chat import Conversation, Message
from app.services.chat_service import cleanup_empty_conversations


def test_normalize_base_url_strips_endpoint_suffixes() -> None:
    assert normalize_base_url("https://api.example.com/v1/chat/completions") == "https://api.example.com/v1"
    assert normalize_base_url("https://api.example.com/v1/embeddings/") == "https://api.example.com/v1"
    assert normalize_base_url("https://api.example.com/v1/models") == "https://api.example.com/v1"
    assert normalize_base_url("https://openrouter.ai/api/v1/") == "https://openrouter.ai/api/v1"
    assert normalize_base_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"


def test_pin_ordering_empty_chat_cleanup_and_subject_filter(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "scoreos_pins",
        ocr_engine="auto",
        enable_docling=False,
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        sub = client.post("/api/v1/subjects", json={"name": "Discrete Math"}).json()
        sid = sub["id"]

        # Create 3 conversations: two pinned, one unpinned
        c1 = client.post("/api/v1/chat/conversations", json={"title": "Old Unpinned", "subject_id": sid}).json()
        c2 = client.post("/api/v1/chat/conversations", json={"title": "Pin Alpha", "subject_id": sid}).json()
        c3 = client.post("/api/v1/chat/conversations", json={"title": "Pin Beta"}).json()

        # Pin both c2 and c3 (unlimited pins allowed)
        for cid in (c2["id"], c3["id"]):
            r = client.patch(f"/api/v1/chat/conversations/{cid}", json={"is_pinned": True})
            assert r.status_code == 200
            assert r.json()["is_pinned"] is True

        # Add a real message to c1 so it shouldn't be deleted as empty, and age all 3 chats
        SessionLocal = get_session_factory()
        stale_time = datetime.now(timezone.utc) - timedelta(minutes=45)
        with SessionLocal() as db:
            db.add(Message(conversation_id=c1["id"], role="user", content="Hello notes"))
            stale_empty = Conversation(title="Abandoned Empty", scope_type="library", is_pinned=False)
            db.add(stale_empty)
            db.flush()
            stale_empty_id = stale_empty.id

            stale_pinned_empty = Conversation(title="Pinned Empty", scope_type="library", is_pinned=True)
            db.add(stale_pinned_empty)
            db.flush()
            stale_pinned_empty_id = stale_pinned_empty.id

            for row in db.query(Conversation).all():
                row.created_at = stale_time
                row.updated_at = stale_time
            db.commit()

            removed = cleanup_empty_conversations(db, older_than_minutes=30)
            # Only unpinned empty chat stale > 30m should be removed
            assert removed == 1

        # Verify listing order: pinned first, unpinned last
        listed = client.get("/api/v1/chat/conversations")
        assert listed.status_code == 200
        ids = [item["id"] for item in listed.json()]
        assert stale_empty_id not in ids
        assert stale_pinned_empty_id in ids
        assert c2["id"] in ids
        assert c3["id"] in ids
        assert c1["id"] in ids
        # All pinned chats appear before unpinned c1
        pinned_flags = [item["is_pinned"] for item in listed.json()]
        assert pinned_flags == sorted(pinned_flags, reverse=True)

        # Subject filter returns only conversations linked to Discrete Math
        filtered = client.get(f"/api/v1/chat/conversations?subject_id={sid}")
        assert filtered.status_code == 200
        f_ids = {item["id"] for item in filtered.json()}
        assert {c1["id"], c2["id"]} == f_ids


def test_fetch_models_preview_and_storage_delete_controls(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "scoreos_storage",
        ocr_engine="auto",
        enable_docling=False,
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        # Provider creation normalizes /chat/completions suffix and preserves max_tokens=0 / timeout=300
        prov = client.post(
            "/api/v1/providers",
            json={
                "name": "Custom Test",
                "provider_type": "openai_compatible",
                "base_url": "https://api.example.com/v1/chat/completions",
                "api_key": "sk-test-secret-999999",
                "chat_model": "model-a",
                "max_tokens": 0,
                "timeout_seconds": 300,
            },
        )
        assert prov.status_code == 201
        pdata = prov.json()
        assert pdata["base_url"] == "https://api.example.com/v1"
        assert pdata["max_tokens"] == 0
        assert pdata["timeout_seconds"] == 300

        # Fetch models preview works with saved provider_id (no key echoed)
        with patch(
            "app.services.chat_service.list_models",
            new=AsyncMock(return_value=["model-a", "model-b", "embed-x"]),
        ):
            fm = client.post(
                "/api/v1/providers/fetch-models",
                json={"provider_id": pdata["id"]},
            )
            assert fm.status_code == 200
            assert fm.json()["models"] == ["model-a", "model-b", "embed-x"]

        # Create subject, upload document, create backup
        sub = client.post("/api/v1/subjects", json={"name": "Calculus"}).json()
        upload = client.post(
            "/api/v1/documents/upload",
            data={"subject_id": sub["id"], "category": "notes"},
            files={"files": ("notes.txt", b"Fundamental theorem of calculus", "text/plain")},
        )
        assert upload.status_code == 201

        backup = client.post("/api/v1/storage/backup")
        assert backup.status_code == 200
        bname = backup.json()["filename"]

        # Path traversal rejected
        bad_del = client.delete("/api/v1/storage/backups/..%2Fsecret.key")
        assert bad_del.status_code in (400, 404)

        # Valid backup deletion
        ok_del = client.delete(f"/api/v1/storage/backups/{bname}")
        assert ok_del.status_code == 204
        assert client.get("/api/v1/storage/backups").json() == []

        # Create another backup and test delete-all keeping providers
        b2 = client.post("/api/v1/storage/backup")
        assert b2.status_code == 200

        wipe = client.post("/api/v1/storage/delete-all", json={"keep_providers": True})
        assert wipe.status_code == 200
        assert wipe.json()["ok"] is True
        assert wipe.json()["kept_providers"] is True

        assert client.get("/api/v1/subjects").json() == []
        assert client.get("/api/v1/documents").json()["items"] == []
        assert client.get("/api/v1/documents").json()["total"] == 0
        assert client.get("/api/v1/chat/conversations").json() == []
        assert client.get("/api/v1/storage/backups").json() == []
        assert len(client.get("/api/v1/providers").json()) == 1

        # Now delete-all WITHOUT keeping providers wipes providers too
        wipe2 = client.post("/api/v1/storage/delete-all", json={"keep_providers": False})
        assert wipe2.status_code == 200
        assert client.get("/api/v1/providers").json() == []


def test_vision_streaming_and_cloudflare_524_handling(tmp_path: Path) -> None:
    import json
    from contextlib import contextmanager
    from PIL import Image
    from app.document_processing.ocr.vision_ocr import (
        _format_http_error,
        transcribe_page_with_vision,
    )

    msg = _format_http_error(524, "<!DOCTYPE html><html><body>Cloudflare timeout</body></html>")
    assert "524" in msg
    assert "<!doctype" not in msg.lower()
    assert "<html" not in msg.lower()

    img_path = tmp_path / "page3.png"
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(img_path, format="PNG")

    sse_lines = [
        'data: {"choices":[{"delta":{"reasoning_content":"Thinking..."}}]}',
        'data: {"choices":[{"delta":{"content":"Sum Rule: "}}]}',
        'data: {"choices":[{"delta":{"content":"$|A \\\\cup B| = |A| + |B|$"}}]}',
        "data: [DONE]",
    ]
    calls = {"n": 0}

    class _FakeResp:
        def __init__(self, status_code: int, lines: list[str] | None = None, body: bytes = b"") -> None:
            self.status_code = status_code
            self.headers = {"content-type": "text/event-stream"} if lines else {"content-type": "text/html"}
            self._lines = lines or []
            self._body = body

        def read(self) -> bytes:
            return self._body

        def iter_lines(self):
            yield from self._lines

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        @contextmanager
        def stream(self, method: str, url: str, headers=None, json=None):
            assert json is not None and json.get("stream") is True
            assert json.get("reasoning_effort") == "none"
            assert "max_tokens" not in json
            calls["n"] += 1
            if calls["n"] == 1:
                yield _FakeResp(524, body=b"<!DOCTYPE html><html>524</html>")
            else:
                yield _FakeResp(200, lines=sse_lines)

    with patch("app.document_processing.ocr.vision_ocr.httpx.Client", _FakeClient), patch(
        "app.document_processing.ocr.vision_ocr.time.sleep", return_value=None
    ):
        res = transcribe_page_with_vision(
            img_path,
            base_url="https://api.sandbase.ai/v1/chat/completions",
            api_key="sk-fake",
            model="deepseek/deepseek-v4.1-flash:free",
            timeout_seconds=300,
        )
    assert calls["n"] == 2
    assert res.warning is None
    assert "Sum Rule:" in res.text
    assert "|A \\cup B|" in res.text


def test_stop_all_processes_endpoint(tmp_path: Path) -> None:
    from app.models.document import Document, ProcessingJob

    settings = Settings(
        data_dir=tmp_path / "scoreos_stop_all",
        ocr_engine="auto",
        enable_docling=False,
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        # Idle call succeeds cleanly
        idle = client.post("/api/v1/processing/stop-all")
        assert idle.status_code == 200
        assert idle.json()["ok"] is True
        assert idle.json()["cancelled_jobs"] == 0

        # Insert an active job + doc with prior saved words (should revert to completed, not wiped!)
        SessionLocal = get_session_factory()
        with SessionLocal() as db:
            doc = Document(
                original_filename="notes.pdf",
                stored_path="uploads/notes.pdf",
                file_ext="pdf",
                mime_type="application/pdf",
                file_size=123,
                sha256_hash="abc123",
                status="extracting",
                page_count=5,
                word_count=900,
            )
            db.add(doc)
            db.flush()
            job = ProcessingJob(
                document_id=doc.id,
                job_type="reprocess",
                status="extracting",
                stage_message="Reading page 2…",
            )
            db.add(job)
            db.commit()
            doc_id = doc.id
            job_id = job.id

        stopped = client.post("/api/v1/processing/stop-all")
        assert stopped.status_code == 200
        assert stopped.json()["ok"] is True
        assert stopped.json()["cancelled_jobs"] == 1

        with SessionLocal() as db:
            j = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
            d = db.query(Document).filter(Document.id == doc_id).first()
            assert j is not None and j.status == "failed" and j.stage_message == "Stopped by user"
            assert d is not None and d.status == "completed" and d.word_count == 900


def test_process_timings_recorded_for_documents_pages_and_jobs(tmp_path: Path) -> None:
    import time

    settings = Settings(
        data_dir=tmp_path / "scoreos_timings",
        ocr_engine="auto",
        enable_docling=False,
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        up = client.post(
            "/api/v1/documents/upload",
            data={"category": "lecture_notes"},
            files={"files": ("timing.txt", b"Calculus derivative rules and proofs.", "text/plain")},
        )
        assert up.status_code == 201
        doc_id = up.json()["results"][0]["document"]["id"]

        for _ in range(40):
            d = client.get(f"/api/v1/documents/{doc_id}").json()
            if d["status"] == "completed":
                break
            time.sleep(0.15)
        assert d["status"] == "completed"
        assert isinstance(d["processing_ms"], int) and d["processing_ms"] >= 0

        jobs = client.get("/api/v1/jobs").json()
        assert len(jobs) >= 1
        assert isinstance(jobs[0]["duration_ms"], int) and jobs[0]["duration_ms"] >= 0

        pages = client.get(f"/api/v1/documents/{doc_id}/pages").json()
        assert len(pages) == 1
        assert "duration_ms" in pages[0]


def test_contextual_followup_query_enrichment(tmp_path: Path) -> None:
    from app.models.chat import Conversation, Message
    from app.services.chat_service import _build_contextual_retrieval_query

    settings = Settings(
        data_dir=tmp_path / "scoreos_ctx_q",
        ocr_engine="auto",
        enable_docling=False,
        auto_seed_local_embeddings=False,
    )
    app = create_app(settings_override=settings, use_keyring=False)
    with TestClient(app):
        SessionLocal = get_session_factory()
        with SessionLocal() as db:
            conv = Conversation(title="Test", scope_type="library")
            db.add(conv)
            db.flush()
            t0 = datetime.now(timezone.utc)
            m1 = Message(
                conversation_id=conv.id,
                role="user",
                content="Explain the Product Rule in combinatorics",
                created_at=t0 - timedelta(seconds=20),
            )
            m2 = Message(
                conversation_id=conv.id,
                role="user",
                content="Give one more example of it",
                created_at=t0 - timedelta(seconds=10),
            )
            m3 = Message(
                conversation_id=conv.id,
                role="user",
                content="What is the Pigeonhole Principle and how is it proved?",
                created_at=t0,
            )
            db.add_all([m1, m2])
            db.commit()

            enriched = _build_contextual_retrieval_query(
                db, conversation_id=conv.id, exclude_message_id=m2.id, user_text=m2.content
            )
            assert "Product Rule" in enriched
            assert "example" in enriched

            db.add(m3)
            db.commit()

            # Standalone multi-word question is NOT rewritten (0ms overhead!)
            standalone = _build_contextual_retrieval_query(
                db, conversation_id=conv.id, exclude_message_id=m3.id, user_text=m3.content
            )
            assert standalone == m3.content
