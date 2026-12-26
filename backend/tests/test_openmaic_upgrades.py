from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.ai.providers.capabilities import ImageCapabilityResult
from app.ai.providers.openai_compat import AIProviderError
from app.core.config import Settings
from app.database.session import get_session_factory
from app.document_processing.vision_client import VisionPageResult
from app.main import create_app
from app.models.chat import Message


def _wait_doc(client: TestClient, doc_id: str, timeout_s: float = 20.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        d = client.get(f"/api/v1/documents/{doc_id}").json()
        if d["status"] in ("completed", "failed"):
            return d
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for {doc_id}")


def test_user_configurable_chat_fallback_failover(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "fb_chat", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        client.post(
            "/api/v1/providers",
            json={
                "name": "Primary Flaky",
                "provider_type": "openai_compatible",
                "base_url": "https://primary.example.com/v1",
                "api_key": "sk-prim",
                "chat_model": "model-primary",
                "is_default_chat": True,
            },
        )
        p2 = client.post(
            "/api/v1/providers",
            json={
                "name": "Backup Reliable",
                "provider_type": "openai_compatible",
                "base_url": "https://backup.example.com/v1",
                "api_key": "sk-back",
                "chat_model": "model-backup",
            },
        ).json()

        r_fb = client.post("/api/v1/providers/fallback", json={"role": "chat", "provider_id": p2["id"]})
        assert r_fb.status_code == 200
        routing = r_fb.json()
        assert routing["text"]["fallback_provider_id"] == p2["id"]
        assert routing["text"]["fallback_model"] == "model-backup"

        conv_id = client.post("/api/v1/chat/conversations", json={"title": "Failover Test"}).json()["id"]
        tried_urls: list[str] = []

        async def fake_stream(**kwargs):
            tried_urls.append(kwargs["base_url"])
            if "primary" in kwargs["base_url"]:
                raise AIProviderError("HTTP 503: Provider overloaded")
            yield "Answered safely by backup!"

        with patch("app.services.chat_service.stream_chat_completion", side_effect=fake_stream):
            sse = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": "Explain Bayes theorem"},
            )
        assert sse.status_code == 200
        assert "Answered safely by backup!" in sse.text
        assert tried_urls == ["https://primary.example.com/v1", "https://backup.example.com/v1"]

        detail = client.get(f"/api/v1/chat/conversations/{conv_id}").json()
        asst = detail["messages"][1]
        assert asst["provider_name"] == "Backup Reliable"
        assert asst["model_used"] == "model-backup"


def test_smart_rolling_memory_compaction_and_no_skills_endpoint(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "memory_no_skills", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        # Skills feature completely removed
        assert client.get("/api/v1/chat/skills").status_code == 404

        client.post(
            "/api/v1/providers",
            json={
                "name": "Tutor LLM",
                "provider_type": "openai_compatible",
                "base_url": "https://tutor.example.com/v1",
                "api_key": "sk-tutor",
                "chat_model": "tutor-model",
                "is_default_chat": True,
            },
        )
        conv_id = client.post("/api/v1/chat/conversations", json={"title": "Long Calculus Chat"}).json()["id"]

        t0 = datetime.now(timezone.utc) - timedelta(minutes=20)
        with get_session_factory()() as db:
            for i in range(10):
                db.add(
                    Message(
                        conversation_id=conv_id,
                        role="user" if i % 2 == 0 else "assistant",
                        content=f"Turn {i}: Discussed Green theorem and line integrals detail {i}.",
                        created_at=t0 + timedelta(minutes=i),
                    )
                )
            db.commit()

        captured_sys: list[str] = []

        async def fake_stream(**kwargs):
            captured_sys.append(kwargs["messages"][0]["content"])
            yield "Here is the summary."

        with patch(
            "app.services.chat_service.complete_chat_text",
            new=AsyncMock(return_value="- Covered Green's Theorem converting line integrals to double integrals."),
        ), patch("app.services.chat_service.stream_chat_completion", side_effect=fake_stream):
            sse = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": "Explain Green's theorem simply"},
            )
        assert sse.status_code == 200
        assert "conversation_memory" in captured_sys[0]
        assert "Green's Theorem" in captured_sys[0]

        detail = client.get(f"/api/v1/chat/conversations/{conv_id}").json()
        assert detail["summary_msg_count"] == 2
        assert "Green's Theorem" in (detail["summary_text"] or "")


def test_persisted_tagged_and_uploaded_file_refs_and_supporting_rag(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "mentions_rag", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        client.post(
            "/api/v1/providers",
            json={
                "name": "Chat LLM",
                "provider_type": "openai_compatible",
                "base_url": "https://chat.example.com/v1",
                "api_key": "sk-chat",
                "chat_model": "chat-model",
                "is_default_chat": True,
            },
        )
        up = client.post(
            "/api/v1/documents/upload",
            data={"category": "lecture_notes"},
            files=[
                ("files", ("target_doc.txt", b"AlphaProtocol uses quantum key exchange with BB84.", "text/plain")),
                ("files", ("other_notes.txt", b"Dijkstra computes shortest paths in weighted graphs with non-negative edges.", "text/plain")),
            ],
        )
        assert up.status_code == 201
        docs = {r["document"]["original_filename"]: _wait_doc(client, r["document"]["id"]) for r in up.json()["results"]}
        target_id = docs["target_doc.txt"]["id"]
        other_id = docs["other_notes.txt"]["id"]

        conv_id = client.post("/api/v1/chat/conversations", json={"title": "Doc Target"}).json()["id"]
        seen_prompts: list[str] = []

        async def fake_stream(**kwargs):
            seen_prompts.append(kwargs["messages"][0]["content"] + "\n" + kwargs["messages"][-1]["content"])
            yield "Done."

        with patch("app.services.chat_service.stream_chat_completion", side_effect=fake_stream):
            sse = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={
                    "content": "Summarize AlphaProtocol and also mention Dijkstra shortest paths",
                    "uploaded_document_ids": json.dumps([target_id]),
                    "mention_document_ids": json.dumps([other_id]),
                },
            )
        assert sse.status_code == 200
        # User message persists exact uploaded + tagged refs right in meta AND on reload!
        detail = client.get(f"/api/v1/chat/conversations/{conv_id}").json()
        user_refs = detail["messages"][0]["refs"]
        by_label = {r["label"]: r["origin"] for r in user_refs}
        assert by_label["target_doc.txt"] == "uploaded"
        assert by_label["other_notes.txt"] == "tagged"

        combined = seen_prompts[0]
        assert "AlphaProtocol" in combined
        assert "Dijkstra" in combined


def test_os_actions_removed_from_chat_and_workspace_syllabus_import_works(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "workspace_syllabus", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    syllabus_text = (
        b"Course Code: CS401\n"
        b"Credits: 4\n"
        b"Max Marks: 100\n"
        b"Unit 1: Process Management\n"
        b"- CPU Scheduling\n"
        b"- Deadlocks and Banker Algorithm\n"
        b"Unit 2: Memory Management\n"
        b"- Paging, Segmentation, Virtual Memory\n"
    )

    with TestClient(app) as client:
        # 1. Verify OS Action Engine is NOT present in AI Chat
        client.post(
            "/api/v1/providers",
            json={
                "name": "Chat Only LLM",
                "provider_type": "openai_compatible",
                "base_url": "https://chatonly.example.com/v1",
                "api_key": "sk-chat",
                "chat_model": "chat-only",
                "is_default_chat": True,
            },
        )
        conv_id = client.post("/api/v1/chat/conversations", json={"title": "No Actions"}).json()["id"]

        async def fake_stream(**_kwargs):
            yield "Regular study answer only."

        with patch("app.services.chat_service.stream_chat_completion", side_effect=fake_stream):
            sse = client.post(
                f"/api/v1/chat/conversations/{conv_id}/messages/stream",
                data={"content": "Switch to dark mode and create a subject called Physics"},
            )
        assert sse.status_code == 200
        assert "event: actions" not in sse.text
        assert client.get("/api/v1/subjects").json() == []
        assert client.get("/api/v1/settings").json()["general"]["theme"] == "light"
        conv_detail = client.get(f"/api/v1/chat/conversations/{conv_id}").json()
        assert "action_results" not in conv_detail["messages"][1]

        # 2. Verify Workspace Import Syllabus works offline (regex fallback) and links Library file
        parse_res = client.post(
            "/api/v1/subjects/import-syllabus/parse",
            files={"file": ("Operating_Systems_Syllabus.txt", syllabus_text, "text/plain")},
        )
        assert parse_res.status_code == 200
        draft = parse_res.json()
        assert draft["parser_used"] == "local_regex"
        assert draft["code"] == "CS401"
        assert draft["credits"] == 4.0
        assert draft["max_marks"] == 100.0
        assert len(draft["units"]) == 2
        assert draft["document_id"] is not None

        commit_res = client.post(
            "/api/v1/subjects/import-syllabus/commit",
            json={
                "subject_name": "Operating Systems",
                "code": draft["code"],
                "credits": draft["credits"],
                "max_marks": draft["max_marks"],
                "document_id": draft["document_id"],
                "units": draft["units"],
            },
        )
        assert commit_res.status_code == 200
        committed = commit_res.json()
        assert committed["created_subject"] is True
        assert committed["units_added"] == 2
        assert committed["topics_added"] == 5

        updated_doc = client.get(f"/api/v1/documents/{draft['document_id']}").json()
        assert updated_doc["subject_id"] == committed["subject_id"]
        assert updated_doc["category"] == "syllabus"

        # 3. Verify LLM JSON syllabus parser path too
        mocked_llm_json = json.dumps(
            {
                "subject_name": "Quantum Mechanics",
                "code": "PH301",
                "credits": 3,
                "max_marks": 100,
                "units": [
                    {
                        "unit_number": 1,
                        "title": "Wave-Particle Duality",
                        "topics": ["de Broglie Wavelength", "Uncertainty Principle"],
                    }
                ],
            }
        )
        with patch("app.services.syllabus_import_service.complete_chat_text", new=AsyncMock(return_value=mocked_llm_json)):
            llm_parse = client.post(
                "/api/v1/subjects/import-syllabus/parse",
                data={"text": "Quantum Mechanics PH301 Unit 1 Wave-Particle Duality"},
            )
        assert llm_parse.status_code == 200
        llm_draft = llm_parse.json()
        assert llm_draft["parser_used"].startswith("ai:")
        assert llm_draft["subject_name"] == "Quantum Mechanics"
        assert llm_draft["units"][0]["topics"] == ["de Broglie Wavelength", "Uncertainty Principle"]


def test_sanitizer_chunker_dedup_latex_and_live_page_progress(tmp_path: Path) -> None:
    from app.document_processing.chunking.sanitizer import (
        count_clean_words,
        has_live_repetition_loop,
        is_meaningful_chunk,
        sanitize_page_text,
    )
    from app.document_processing.chunking.semantic_chunker import chunk_pages
    from app.document_processing.parsers.base import ParsedPage
    from app.document_processing.parsers.page_renderer import run_vision_on_page_images

    # 1. &nbsp; repetition spam detection & cleanup
    spam = "Q1. State the pigeonhole principle." + ("&nbsp;" * 80) + "sp;&nbsp;sp;"
    assert has_live_repetition_loop(spam) is True
    cleaned = sanitize_page_text(spam)
    assert "&nbsp;" not in cleaned
    assert "sp;" not in cleaned
    assert "pigeonhole principle" in cleaned
    assert is_meaningful_chunk("&nbsp; &nbsp; ... ---", min_chars=10) is False
    assert count_clean_words(spam) == 5

    # 2. Chunker preserves LaTeX display math, drops junk, deduplicates identical chunks
    p1 = ParsedPage(
        page_number=1,
        text_content=(
            "# Eigenvalues\n\n"
            "Consider the matrix equation:\n\n"
            "$$\n\\begin{bmatrix} a & b \\\\ c & d \\end{bmatrix} v = \\lambda v\n$$\n\n"
            + ("&nbsp;" * 50)
        ),
        extraction_method="vision",
    )
    p2 = ParsedPage(page_number=2, text_content="--- ... &nbsp;&nbsp;", extraction_method="vision")
    p3 = ParsedPage(
        page_number=3,
        text_content=(
            "# Eigenvalues\n\n"
            "Consider the matrix equation:\n\n"
            "$$\n\\begin{bmatrix} a & b \\\\ c & d \\end{bmatrix} v = \\lambda v\n$$"
        ),
        extraction_method="vision",
    )
    chunks = chunk_pages([p1, p2, p3], target_chars=1600, overlap_chars=120, min_chars=24)
    assert len(chunks) == 1
    assert "\\begin{bmatrix}" in chunks[0].content
    assert "&nbsp;" not in p1.text_content
    assert "&nbsp;" not in p2.text_content
    assert is_meaningful_chunk(p2.text_content) is False

    # 3. Active reading progress reports exact page numbers instead of jumping to last page early
    img1 = tmp_path / "p1.png"
    img2 = tmp_path / "p2.png"
    img1.write_bytes(b"fake")
    img2.write_bytes(b"fake")
    pages = [
        ParsedPage(page_number=1, text_content="", extraction_method="vision"),
        ParsedPage(page_number=2, text_content="", extraction_method="vision"),
    ]
    progress_msgs: list[str] = []

    def fake_on_progress(_done, _total, *, message=None, progress=None):
        if message:
            progress_msgs.append(message)

    run_vision_on_page_images(
        [(0, 1, img1, 10), (1, 2, img2, 10)],
        pages=pages,
        vision_fn=lambda _p: VisionPageResult(text="Clean page text", engine="vision:test"),
        warnings=[],
        on_progress=fake_on_progress,
        total_pages=2,
        vision_max_workers=1,
    )
    assert any("Parsed page 1 (1/2 done)" in m for m in progress_msgs)
    assert any("Parsed all 2 page(s) (2/2)" in m for m in progress_msgs)
    assert not any("Reading pages" in m for m in progress_msgs)


def test_global_search_maps_all_os_entities(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "omni_search", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        sem = client.post("/api/v1/semesters", json={"name": "QuantumSem 2027", "is_current": True}).json()
        sub = client.post(
            "/api/v1/subjects",
            json={"semester_id": sem["id"], "name": "QuantumOptics Lab", "code": "QO101"},
        ).json()
        unit = client.post(
            f"/api/v1/subjects/{sub['id']}/units",
            json={"unit_number": 1, "title": "QuantumOptics Interference"},
        ).json()
        client.post(
            f"/api/v1/units/{unit['id']}/topics",
            json={"title": "QuantumOptics Mach-Zehnder"},
        )
        up = client.post(
            "/api/v1/documents/upload",
            data={"subject_id": sub["id"]},
            files=[("files", ("QuantumOptics_notes.txt", b"QuantumOptics laser cavity modes explained.", "text/plain"))],
        )
        _wait_doc(client, up.json()["results"][0]["document"]["id"])

        client.post(
            "/api/v1/providers",
            json={
                "name": "QuantumOptics Gateway",
                "provider_type": "openai_compatible",
                "base_url": "https://qo.example.com/v1",
                "api_key": "sk-secret",
                "chat_model": "qo-flash",
            },
        )
        conv = client.post("/api/v1/chat/conversations", json={"title": "QuantumOptics Session"}).json()
        with get_session_factory()() as db:
            db.add(Message(conversation_id=conv["id"], role="user", content="Ask about QuantumOptics modes"))
            db.commit()

        client.post("/api/v1/storage/backup")

        res = client.get("/api/v1/search/quick?q=QuantumOptics").json()
        assert len(res["subjects"]) >= 1
        assert len(res["units"]) >= 1
        assert len(res["topics"]) >= 1
        assert len(res["documents"]) >= 1
        assert len(res["content_hits"]) >= 1
        assert len(res["conversations"]) >= 1
        assert len(res["messages"]) >= 1
        assert len(res["providers"]) >= 1
        assert "skills" not in res

        assert len(client.get("/api/v1/search/quick?q=QuantumSem").json()["semesters"]) >= 1
        assert len(client.get("/api/v1/search/quick?q=PYQ").json()["modules"]) >= 1
        assert len(client.get("/api/v1/search/quick?q=backup").json()["backups"]) >= 1
        assert "sk-secret" not in json.dumps(res)


def test_worker_uses_vision_fallback_provider_when_primary_fails(tmp_path: Path) -> None:
    from PIL import Image
    import io

    img = Image.new("RGB", (64, 64), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    settings = Settings(data_dir=tmp_path / "fb_vision", auto_seed_local_embeddings=False)
    app = create_app(settings_override=settings, use_keyring=False)

    with TestClient(app) as client:
        client.post(
            "/api/v1/providers",
            json={
                "name": "Primary Vision",
                "provider_type": "openai_compatible",
                "base_url": "https://v1.example.com/v1",
                "api_key": "sk-v1",
                "image_model": "vision-1",
                "is_default_image": True,
            },
        )
        v2 = client.post(
            "/api/v1/providers",
            json={
                "name": "Fallback Vision",
                "provider_type": "openai_compatible",
                "base_url": "https://v2.example.com/v1",
                "api_key": "sk-v2",
                "image_model": "vision-2",
            },
        ).json()
        assert (
            client.post("/api/v1/providers/fallback", json={"role": "image", "provider_id": v2["id"]}).status_code
            == 200
        )

        calls: list[str] = []

        def fake_vision(_path, **kwargs):
            calls.append(kwargs["model"])
            if kwargs["model"] == "vision-1":
                return VisionPageResult(text="", engine="vision:vision-1", warning="HTTP 503")
            return VisionPageResult(text="Recovered text from fallback vision-2!", engine="vision:vision-2")

        with patch(
            "app.document_processing.worker.check_model_image_capability",
            return_value=ImageCapabilityResult(capable=True, source="models_metadata", reason="ok"),
        ), patch("app.document_processing.worker.transcribe_page_with_vision", side_effect=fake_vision):
            up = client.post(
                "/api/v1/documents/upload",
                files=[("files", ("slide.png", png_bytes, "image/png"))],
            )
            doc = _wait_doc(client, up.json()["results"][0]["document"]["id"])

        assert calls == ["vision-1", "vision-2"]
        assert doc["status"] == "completed"
        assert doc["vision_engine"] == "vision:vision-2"
