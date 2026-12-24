# ScoreOS — API Design (`/api/v1`)

Base URL: `http://127.0.0.1:8000/api/v1`  
Content-Type: `application/json` (except multipart uploads & SSE streams).  
All error responses follow: `{ "error": { "code": "...", "message": "...", "details": ... } }`.

## 1. System & Health
- `GET /health` — Backend status, SQLite check, Qdrant status, OCR engine status, version.
- `GET /dashboard/summary` — Real DB metrics (`subjects_count`, `documents_count`, `indexed_documents_count`, `topics_count`, `completed_topics_count`, `chunks_count`, `embedded_chunks_count`, `current_semester`, `recent_subjects`, `recent_documents`, `active_jobs`, `recent_activity`, `ai_configured`, `embedding_configured`, `doc_type_breakdown`).
- `WS /ws/events` — Real-time events: `job.updated`, `document.updated`, `system.notice`.

## 2. Academic Workspace (Semesters, Subjects, Syllabus)
- `GET /semesters`
- `POST /semesters`
- `PATCH /semesters/{id}`
- `DELETE /semesters/{id}`
- `GET /subjects` (`?semester_id=&search=`)
- `POST /subjects`
- `GET /subjects/{id}` — Full detail including counts, units, recent activity, documents count.
- `PATCH /subjects/{id}`
- `DELETE /subjects/{id}` (confirm cascade or unlink docs; unlinks docs cleanly while deleting syllabus hierarchy)
- `POST /subjects/{id}/touch` — Updates `last_accessed_at` for "Continue Learning".
- `GET /subjects/{id}/syllabus` — Nested units & topics tree.
- `POST /subjects/{id}/units`
- `PATCH /units/{unit_id}`
- `DELETE /units/{unit_id}`
- `POST /units/{unit_id}/topics`
- `PATCH /topics/{topic_id}`
- `DELETE /topics/{topic_id}`

## 3. Document Library & Processing
- `GET /documents` (`?search=&subject_id=&file_ext=&category=&status=&limit=&offset=&sort=`)
- `POST /documents/upload` — Multipart multi-file upload (`files[]`, optional `subject_id`, `unit_id`, `topic_id`, `category`). Validates files, deduplicates by SHA-256 (returns `duplicate_of` info cleanly without re-indexing), persists to disk, enqueues async processing.
- `GET /documents/{id}` — Full metadata, warnings, processing job history, chunk/page/asset counts.
- `PATCH /documents/{id}` — Update `subject_id`, `unit_id`, `topic_id`, `category`, `original_filename` label.
- `DELETE /documents/{id}` — Deletes DB rows, FTS5 entries, Qdrant points, and local files safely.
- `POST /documents/{id}/reprocess` — Retries/reprocesses document cleanly without duplicate indexing.
- `GET /documents/{id}/pages` — Paginated extracted page text, tables, extraction method, OCR confidence, preview URL.
- `GET /documents/{id}/chunks` — Paginated semantic chunks with metadata & embedding status.
- `GET /documents/{id}/assets` — Extracted images & page previews.
- `POST /documents/from-note` — Body: `{ title, content, subject_id?, unit_id?, topic_id?, category? }`. Saves an AI explanation or note directly as a searchable Markdown document and queues indexing.
- `GET /documents/{id}/file` — Streams original uploaded file for local preview/download using RFC 5987 UTF-8 `Content-Disposition`.
- `GET /assets/{asset_id}/file` — Streams extracted asset/preview image safely.
- `GET /jobs` (`?status=&limit=`) — Recent and active processing jobs with persisted `duration_ms`.
- `POST /processing/stop-all` — Immediately cancels running document processing tasks and safely restores previously extracted documents.

## 4. Local Knowledge Search & Retrieval
- `POST /search` — Body: `{ query, subject_id?, unit_id?, topic_id?, category?, file_ext?, mode: "hybrid" | "keyword" | "semantic", top_k? }`. Returns ranked chunks with document metadata, scores, retrieval source (`hybrid` / `vector` / `keyword`), and `retrieval_info` describing whether semantic search was active or unavailable (never silently faked).
- `GET /search/quick` (`?q=`) — Fast global search (`Ctrl+K`) returning matching subjects, topics, documents, and `content_hits` directly inside indexed notes via FTS5.

## 5. AI Providers & Configuration
- `GET /providers/routing` — Active slot routing summary (Text, Vision, Embeddings) plus offline `multilingual-e5-small` cache status.
- `GET /providers` — Lists configured providers (returns `has_api_key` + `api_key_hint`, never plaintext keys).
- `POST /providers` — Adds provider config (encrypts API key at rest).
- `PATCH /providers/{id}` — Updates config; omitting `api_key` preserves existing encrypted key.
- `DELETE /providers/{id}`
- `POST /providers/{id}/test` — Calls `/models` or lightweight probe and checks configured chat/embedding model connectivity; returns status & latency.
- `POST /providers/{id}/models` — Queries OpenAI-compatible `/models` endpoint for model picker assistance.
- `POST /providers/fetch-models` — Live model-list preview using form values (`provider_type`, `base_url`, `api_key`, or saved `provider_id`).
- `POST /providers/local-embeddings/download` — One-click download & activation of `intfloat/multilingual-e5-small` (~118 MB ONNX, requires `fastembed`).
- `POST /providers/{id}/set-default` — Body: `{ role: "chat" | "image" | "ocr" | "embedding" }`.

## 6. AI Chat & Grounded RAG Conversations
- `GET /chat/conversations` (`?subject_id=`)
- `POST /chat/conversations` — Body: `{ title?, scope_type, subject_id?, topic_id? }`.
- `GET /chat/conversations/{id}` — Conversation detail + ordered messages + citations + attachments.
- `PATCH /chat/conversations/{id}` — Rename or change scope.
- `DELETE /chat/conversations/{id}`
- `POST /chat/conversations/{id}/messages/stream` — Multipart or JSON (supports image/file attachments, `reasoning_mode`, `allow_general_knowledge`, `use_web_search`). Runs hybrid RAG retrieval scoped to conversation, detects syllabus gaps before calling the LLM, and streams SSE events:
  - `event: meta` (`user_message`, `assistant_message_id`, `retrieval_info`, `citations`, optional `syllabus_gap`)
  - `event: delta` (`{ content: "..." }`)
  - `event: done` (`assistant_message` including `duration_ms`)
  - `event: error` (`{ message: "..." }`)
- `POST /chat/conversations/{id}/regenerate` — Re-runs retrieval & generation for the last user turn (`reasoning_mode` supported), streaming SSE.

## 7. Modules, Settings & Storage
- `GET /modules` — All registered module manifests merged with live DB `enabled` states.
- `PATCH /modules/{module_id}` — Enable/disable (rejects disabling core modules or activating unimplemented future modules with clear 400 error).
- `GET /settings` — General app settings, base prompt, learner profile preferences.
- `PATCH /settings` — Persists general settings and/or learner preferences.
- `GET /storage/stats` — Paths, SQLite size, Qdrant index size, uploads size, assets size, total disk usage, table counts, integrity check status, embedding coverage.
- `POST /storage/integrity-check` — Runs `PRAGMA integrity_check` and reconciles orphaned jobs/chunks.
- `POST /storage/reindex` — Enqueues `embed_only` or full `reprocess` for all documents (e.g., after configuring an embedding model).
- `POST /storage/backup` — Creates timestamped local ZIP backup in `data/backups/` (excludes raw API master key for safety) and returns metadata/download link.
- `GET /storage/backups` — Lists existing local backups.
- `GET /storage/backups/{filename}` — Downloads a local backup safely.
- `DELETE /storage/backups/{filename}` — Deletes a local backup safely (path-traversal protected).
- `POST /storage/delete-all` — Wipes local workspace data (subjects, documents, indexes, chats, backups) with optional `keep_providers` flag.
