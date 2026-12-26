from __future__ import annotations

import io
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import docx
from fastapi.testclient import TestClient
from PIL import Image

from app.ai.providers.capabilities import (
    ImageCapabilityResult,
    check_model_image_capability,
    invalidate_image_capability_cache,
    is_image_unsupported_error,
)
from app.core.config import Settings
from app.main import create_app


def _make_text_pdf_bytes(text: str) -> bytes:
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


def _tiny_png() -> bytes:
    img = Image.new("RGB", (32, 32), color=(255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _wait_for_doc(client: TestClient, doc_id: str, timeout_s: float = 20.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        d = client.get(f"/api/v1/documents/{doc_id}").json()
        if d["status"] in ("completed", "failed"):
            return d
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for {doc_id}")


class _FakeResp:
    def __init__(self, status_code: int, json_data=None, text: str = "") -> None:
        self.status_code = status_code
        self._json = json_data
        self.text = text

    def json(self):
        return self._json


def test_is_image_unsupported_error_detection() -> None:
    assert is_image_unsupported_error(400, "Model does not support image inputs.") is True
    assert is_image_unsupported_error(422, '{"error":"invalid image_url field"}') is True
    assert is_image_unsupported_error(400, "content must be a string") is True
    # Must NOT misclassify unrelated errors as lack of vision
    assert is_image_unsupported_error(503, "content safety screening unavailable") is False
    assert is_image_unsupported_error(400, "image file too large") is False
    assert is_image_unsupported_error(429, "rate limit exceeded") is False


def test_openrouter_models_metadata_detection() -> None:
    invalidate_image_capability_cache()

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            assert url.endswith("/models")
            return _FakeResp(
                200,
                json_data={
                    "data": [
                        {
                            "id": "vendor/vision-pro",
                            "architecture": {"input_modalities": ["text", "image"]},
                        },
                        {
                            "id": "vendor/text-only",
                            "architecture": {"input_modalities": ["text"]},
                        },
                    ]
                },
            )

        def post(self, *args, **kwargs):
            raise AssertionError("Should not run live probe when /models metadata is authoritative")

    with patch("app.ai.providers.capabilities.httpx.Client", _FakeClient):
        vis = check_model_image_capability(
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-test",
            model="vendor/vision-pro",
            provider_type="openrouter",
        )
        txt = check_model_image_capability(
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-test",
            model="vendor/text-only",
            provider_type="openrouter",
        )
    assert vis.capable is True and vis.source == "models_metadata"
    assert txt.capable is False and txt.source == "models_metadata"


def test_ollama_show_detection() -> None:
    invalidate_image_capability_cache()

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            assert url == "http://127.0.0.1:11434/api/show"
            name = (json or {}).get("name")
            if name == "qwen3-vl:4b":
                return _FakeResp(200, json_data={"capabilities": ["completion", "vision"]})
            return _FakeResp(200, json_data={"capabilities": ["completion", "thinking"]})

    with patch("app.ai.providers.capabilities.httpx.Client", _FakeClient):
        vis = check_model_image_capability(
            base_url="http://127.0.0.1:11434/v1",
            api_key=None,
            model="qwen3-vl:4b",
            provider_type="ollama",
        )
        txt = check_model_image_capability(
            base_url="http://127.0.0.1:11434/v1",
            api_key=None,
            model="llama3.2:3b",
            provider_type="ollama",
        )
    assert vis.capable is True and vis.source == "ollama_show"
    assert txt.capable is False and txt.source == "ollama_show"


def test_tiny_image_probe_handles_vision_text_only_and_transient_errors() -> None:
    invalidate_image_capability_cache()

    def _make_client(post_resp: _FakeResp):
        class _C:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, headers=None):
                # /models returns no modality metadata, forcing probe
                return _FakeResp(
                    200,
                    json_data={"data": [{"id": "m-vis"}, {"id": "m-txt"}, {"id": "m-refuse"}, {"id": "m-503"}]},
                )

            def post(self, url, headers=None, json=None):
                return post_resp

        return _C

    with patch(
        "app.ai.providers.capabilities.httpx.Client",
        _make_client(_FakeResp(200, json_data={"choices": [{"message": {"content": "Red"}}]})),
    ):
        r = check_model_image_capability(
            base_url="https://custom.example.com/v1",
            api_key="sk-1",
            model="m-vis",
            force_refresh=True,
        )
    assert r.capable is True and r.source == "image_probe"

    with patch(
        "app.ai.providers.capabilities.httpx.Client",
        _make_client(_FakeResp(400, text="This model does not support image input")),
    ):
        r = check_model_image_capability(
            base_url="https://custom.example.com/v1",
            api_key="sk-1",
            model="m-txt",
            force_refresh=True,
        )
    assert r.capable is False and r.source == "image_probe"

    with patch(
        "app.ai.providers.capabilities.httpx.Client",
        _make_client(_FakeResp(200, json_data={"choices": [{"message": {"content": "I cannot view images."}}]})),
    ):
        r = check_model_image_capability(
            base_url="https://custom.example.com/v1",
            api_key="sk-1",
            model="m-refuse",
            force_refresh=True,
        )
    assert r.capable is False and r.source == "image_probe"

    with patch(
        "app.ai.providers.capabilities.httpx.Client",
        _make_client(_FakeResp(503, text="temporarily unavailable")),
    ):
        r = check_model_image_capability(
            base_url="https://custom.example.com/v1",
            api_key="sk-1",
            model="m-503",
            force_refresh=True,
        )
    assert r.capable is None and r.source == "transient_error"


def test_worker_skips_vision_and_extracts_text_when_model_is_text_only(tmp_path: Path) -> None:
    invalidate_image_capability_cache()
    settings = Settings(data_dir=tmp_path / "cap_worker", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    pdf_bytes = _make_text_pdf_bytes("Bayes Theorem relates conditional probabilities.")
    docx_buf = io.BytesIO()
    d = docx.Document()
    d.add_heading("Probability", level=1)
    d.add_paragraph("Expectation is linear for all random variables.")
    d.save(docx_buf)

    with TestClient(app) as client:
        client.post(
            "/api/v1/providers",
            json={
                "name": "Text Only Misassigned",
                "provider_type": "openai_compatible",
                "base_url": "https://textonly.example.com/v1",
                "api_key": "sk-test",
                "image_model": "pure-text-llm",
                "is_default_image": True,
            },
        )

        vision_calls: list[str] = []

        def fail_if_called(img_path, **_kwargs):
            vision_calls.append(str(img_path))
            raise AssertionError("Vision MUST NOT be called when model lacks image capability!")

        with patch(
            "app.document_processing.worker.check_model_image_capability",
            return_value=ImageCapabilityResult(
                capable=False, source="models_metadata", reason="Model modality is text-only (text->text)"
            ),
        ), patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fail_if_called):
            up = client.post(
                "/api/v1/documents/upload",
                data={"category": "lecture_notes"},
                files=[
                    ("files", ("bayes.pdf", pdf_bytes, "application/pdf")),
                    (
                        "files",
                        (
                            "prob.docx",
                            docx_buf.getvalue(),
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        ),
                    ),
                    ("files", ("scan.png", _tiny_png(), "image/png")),
                ],
            )
            assert up.status_code == 201
            docs = {
                r["document"]["original_filename"]: _wait_for_doc(client, r["document"]["id"])
                for r in up.json()["results"]
            }

        assert vision_calls == []
        # PDF and DOCX extract embedded text cleanly with honest warning
        assert docs["bayes.pdf"]["status"] == "completed"
        assert any("does not support image input" in w for w in docs["bayes.pdf"]["warnings"])
        pages_pdf = client.get(f"/api/v1/documents/{docs['bayes.pdf']['id']}/pages").json()
        assert pages_pdf[0]["extraction_method"] == "pdf_text"
        assert "Bayes Theorem" in pages_pdf[0]["text_content"]

        assert docs["prob.docx"]["status"] == "completed"
        pages_docx = client.get(f"/api/v1/documents/{docs['prob.docx']['id']}/pages").json()
        assert pages_docx[0]["extraction_method"] == "docx"
        assert "Expectation" in pages_docx[0]["text_content"]

        # Image-only PNG fails immediately with actionable explanation
        assert docs["scan.png"]["status"] == "failed"
        assert "does not support image input" in (docs["scan.png"]["error_message"] or "")


def test_chat_and_provider_test_respect_image_capability(tmp_path: Path) -> None:
    invalidate_image_capability_cache()
    settings = Settings(data_dir=tmp_path / "cap_chat", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        prov = client.post(
            "/api/v1/providers",
            json={
                "name": "Text Only Provider",
                "provider_type": "openai_compatible",
                "base_url": "https://textchat.example.com/v1",
                "api_key": "sk-test",
                "chat_model": "text-chat-model",
                "image_model": "text-chat-model",
                "is_default_chat": True,
                "is_default_image": True,
            },
        ).json()

        # Provider /test flags image_ok=False honestly when image_model is text-only
        with patch(
            "app.services.chat_service.test_connection",
            new=AsyncMock(
                return_value={
                    "ok": True,
                    "status": "connected",
                    "message": "Endpoint reachable",
                    "latency_ms": 12,
                    "models_found": 1,
                    "chat_ok": True,
                    "embedding_ok": None,
                }
            ),
        ), patch(
            "app.services.chat_service.check_model_image_capability",
            return_value=ImageCapabilityResult(
                capable=False, source="models_metadata", reason="text-only"
            ),
        ):
            tres = client.post(f"/api/v1/providers/{prov['id']}/test").json()
        assert tres["image_ok"] is False
        assert tres["status"] == "error"
        assert "does NOT support images" in tres["message"]

        conv_id = client.post("/api/v1/chat/conversations", json={"title": "Cap Chat"}).json()["id"]
        seen_messages: list = []

        async def fake_stream(**kwargs):
            seen_messages.append(kwargs["messages"])
            yield "Here is the text answer."

        with patch(
            "app.services.chat_service.check_model_image_capability",
            return_value=ImageCapabilityResult(
                capable=False, source="models_metadata", reason="text-only"
            ),
        ), patch("app.services.chat_service.stream_chat_completion", side_effect=fake_stream):
            # 1. Text + image -> strips image_url and prepends honest notice instead of crashing
            r1 = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": "Explain Bayes theorem"},
                files=[("files", ("fig.png", _tiny_png(), "image/png"))],
            )
            assert r1.status_code == 200
            assert "does not support image input" in r1.text
            assert "Here is the text answer." in r1.text
            assert isinstance(seen_messages[0][-1]["content"], str)

            # 2. Image-only -> skips LLM call completely and explains honestly
            r2 = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": ""},
                files=[("files", ("fig2.png", _tiny_png(), "image/png"))],
            )
            assert r2.status_code == 200
            assert "does not support image input" in r2.text
            assert len(seen_messages) == 1
