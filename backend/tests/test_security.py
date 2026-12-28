"""Security regression tests for ScoreOS local-first hardening."""
from __future__ import annotations

import asyncio
import io
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import ScoreOSError
from app.core.logging_config import redact_secrets
from app.database.session import get_session_factory
from app.document_processing.validators import (
    check_zip_bomb,
    read_upload_limited,
    safe_media_type,
    validate_upload,
)
from app.main import create_app
from app.models.document import Document, DocumentAsset
from app.models.pyq import (
    PyqAnalyticsSnapshot,
    PyqAttempt,
    PyqCluster,
    PyqDuplicatePair,
    PyqInsightsCache,
    PyqMappingHistory,
    PyqPaper,
    PyqQuestion,
    PyqQuestionTopic,
)


def _make_app(tmp_path: Path, name: str):
    settings = Settings(
        data_dir=tmp_path / name,
        auto_seed_local_embeddings=False,
        allowed_hosts="127.0.0.1,localhost,::1,testserver",
    )
    return create_app(settings_override=settings, use_keyring=False)


def test_local_origin_guard_host_origin_websocket_and_nosniff(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "sec_guard")
    with TestClient(app) as client:
        # Allowed Host (case-insensitive) + nosniff header
        ok = client.get("/api/v1/health", headers={"Host": "LOCALHOST:8000"})
        assert ok.status_code == 200
        assert ok.headers.get("x-content-type-options") == "nosniff"

        # DNS rebinding Host blocked
        bad_host = client.get("/api/v1/health", headers={"Host": "evil.example"})
        assert bad_host.status_code == 403

        # Malformed Host returns 403 (never unhandled 500)
        malformed = client.get("/api/v1/health", headers={"Host": "[not-valid"})
        assert malformed.status_code == 403

        # Cross-site mutating request blocked
        csrf = client.post(
            "/api/v1/subjects",
            json={"name": "Blocked"},
            headers={"Host": "127.0.0.1:8000", "Origin": "https://evil.example"},
        )
        assert csrf.status_code == 403

        # Vite dev origin allowed on mutating request
        dev_ok = client.post(
            "/api/v1/subjects",
            json={"name": "Allowed"},
            headers={"Host": "127.0.0.1:8000", "Origin": "http://localhost:5173"},
        )
        assert dev_ok.status_code == 201

        # Cross-site WebSocket rejected with code 1008
        from starlette.websockets import WebSocketDisconnect

        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(
                "/api/v1/ws/events",
                headers={"Host": "127.0.0.1:8000", "Origin": "https://evil.example"},
            ):
                pass
        assert exc_info.value.code == 1008

        # Same/dev origin WebSocket allowed
        with client.websocket_connect(
            "/api/v1/ws/events",
            headers={"Host": "127.0.0.1:8000", "Origin": "http://localhost:5173"},
        ):
            pass


def test_provider_base_url_change_clears_key_and_blocks_metadata(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "sec_provider")
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/providers",
            json={
                "name": "TestCloud",
                "provider_type": "openai_compatible",
                "base_url": "https://api.example-a.com/v1",
                "api_key": "sk-supersecretkey1234567890",
                "chat_model": "gpt-test",
            },
        )
        assert created.status_code == 201
        pid = created.json()["id"]
        assert created.json()["has_api_key"] is True

        # Metadata IP rejected
        meta = client.post(
            "/api/v1/providers",
            json={
                "name": "BadMeta",
                "provider_type": "openai_compatible",
                "base_url": "http://169.254.169.254/latest/meta-data",
            },
        )
        assert meta.status_code == 400

        # Non-HTTP scheme rejected
        ftp = client.post(
            "/api/v1/providers",
            json={
                "name": "BadScheme",
                "provider_type": "openai_compatible",
                "base_url": "file:///etc/passwd",
            },
        )
        assert ftp.status_code == 400

        # Previewing models against a DIFFERENT server must NOT send the saved API key!
        with patch("app.services.chat_service.list_models", new=AsyncMock(return_value=["m1"])) as spy:
            prev_r = client.post(
                "/api/v1/providers/fetch-models",
                json={"provider_id": pid, "base_url": "https://attacker.example/v1"},
            )
            assert prev_r.status_code == 200
            assert spy.await_args.kwargs["api_key"] is None

        # Updating base_url without a new key MUST wipe the stored key!
        upd = client.patch(
            f"/api/v1/providers/{pid}",
            json={"base_url": "https://api.example-b.com/v1"},
        )
        assert upd.status_code == 200
        assert upd.json()["has_api_key"] is False
        assert upd.json()["api_key_hint"] is None


def test_validation_error_strips_input_and_secret_redactor(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "sec_val")
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/providers",
            json={
                "name": "",
                "base_url": "https://api.example.com/v1",
                "api_key": "sk-shouldnotecho1234567890",
            },
        )
        assert r.status_code == 422
        body = r.text
        assert "sk-shouldnotecho1234567890" not in body
        for err in r.json()["error"]["details"]:
            assert "input" not in err
            assert "ctx" not in err

    assert "AIza" not in redact_secrets("key=AIzaSyD1234567890abcdefghijklmnopq")
    assert "AQ." not in redact_secrets("key=AQ.Ab8RN6IzqEWwIfjKXiMIDQfpaqbETO3Q")


def test_upload_mime_hardening_limited_read_webp_and_zip_bomb(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "sec_upload")
    with TestClient(app) as client:
        # Spoofed declared_mime=text/html on .txt MUST be stored and served as text/plain + nosniff
        up = client.post(
            "/api/v1/documents/upload",
            files={"files": ("note.txt", b"<script>alert(1)</script>", "text/html")},
        )
        assert up.status_code == 201
        doc_id = up.json()["results"][0]["document"]["id"]
        assert up.json()["results"][0]["document"]["mime_type"] == "text/plain"

        dl = client.get(f"/api/v1/documents/{doc_id}/file")
        assert dl.status_code == 200
        assert dl.headers["content-type"].startswith("text/plain")
        assert dl.headers.get("x-content-type-options") == "nosniff"

        # Asset endpoint ignores DB-tampered mime_type and serves allow-listed type
        asset_file = tmp_path / "sec_upload" / "extracted_assets" / "x.png"
        asset_file.parent.mkdir(parents=True, exist_ok=True)
        asset_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
        with get_session_factory()() as db:
            a = DocumentAsset(
                document_id=doc_id,
                asset_type="image",
                file_path="extracted_assets/x.png",
                mime_type="text/html",
            )
            db.add(a)
            db.commit()
            aid = a.id
        ar = client.get(f"/api/v1/assets/{aid}/file")
        assert ar.status_code == 200
        assert ar.headers["content-type"].startswith("image/png")

    # WebP check rejects plain RIFF/WAV
    with pytest.raises(ScoreOSError):
        validate_upload("fake.webp", b"RIFF\x00\x00\x00\x00WAVEfmt ", 1024 * 1024)

    # Chunked upload reader rejects oversized files cleanly
    big = UploadFile(filename="big.txt", file=io.BytesIO(b"a" * 2048))
    with pytest.raises(ScoreOSError) as exc:
        asyncio.run(read_upload_limited(big, max_bytes=1024, chunk_size=512))
    assert exc.value.status_code == 413

    # ZIP bomb detector rejects archive whose uncompressed total exceeds limit
    bomb = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"A" * 5000)
    with pytest.raises(ScoreOSError) as zexc:
        check_zip_bomb(bomb, max_uncompressed_bytes=1000)
    assert zexc.value.code == "archive_too_large"
    assert safe_media_type(Path("evil.html")) == "application/octet-stream"


def test_wipe_all_data_clears_all_pyq_tables_and_corrupt_warnings_safe(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "sec_wipe")
    with TestClient(app) as client:
        sid = client.post("/api/v1/subjects", json={"name": "S"}).json()["id"]
        saved = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": sid,
                "title": "Mid Sem 2025",
                "exam_name": "Mid Sem",
                "exam_year": 2025,
                "parser_used": "manual",
                "questions": [{"question_number": "Q1", "question_text": "Explain X.", "marks": 5}],
            },
        ).json()
        # Corrupt field_warnings_json must NOT crash issues_only review queue!
        with get_session_factory()() as db:
            q = db.query(PyqQuestion).filter(PyqQuestion.paper_id == saved["paper_id"]).first()
            q.field_warnings_json = "{corrupt-json"
            db.commit()
        rq = client.get(f"/api/v1/pyq/review-queue?subject_id={sid}&status=issues_only")
        assert rq.status_code == 200

        # Populate overview snapshot & insight cache, then wipe all data
        client.get(f"/api/v1/pyq/intelligence/overview?subject_id={sid}")
        client.post(f"/api/v1/pyq/intelligence/explain?subject_id={sid}")
        client.get(f"/api/v1/pyq/papers?subject_id={sid}")

        w = client.post("/api/v1/storage/delete-all", json={"keep_providers": True})
        assert w.status_code == 200

        with get_session_factory()() as db:
            for model in (
                PyqAttempt,
                PyqQuestionTopic,
                PyqMappingHistory,
                PyqDuplicatePair,
                PyqAnalyticsSnapshot,
                PyqInsightsCache,
                PyqQuestion,
                PyqCluster,
                PyqPaper,
            ):
                assert db.query(model).count() == 0
        from app.services.pyq_service import _PAPER_AUDIT_CACHE

        assert len(_PAPER_AUDIT_CACHE) == 0
