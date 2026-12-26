# ScoreOS — Database Schema

ScoreOS uses **SQLite** (WAL mode, `foreign_keys = ON`) managed with **SQLAlchemy 2.0** and **Alembic**, paired with **SQLite FTS5** for exact keyword search and **Qdrant Local** for dense vector search.

Primary keys are UUID strings (`CHAR(36)`). All timestamps are timezone-aware UTC ISO-8601 values.

## 1. Academic Hierarchy & Organization

### `semesters`
- `id` PK (UUID)
- `name` (e.g., `Semester 1`, `Fall 2026`)
- `academic_year` (nullable string, e.g., `2026-27`)
- `is_current` (boolean, default false)
- `sort_order` (integer, default 0)
- `created_at`, `updated_at`

### `subjects`
- `id` PK (UUID)
- `semester_id` FK -> `semesters.id` (nullable, ON DELETE SET NULL)
- `name` (string, required)
- `code` (string, nullable)
- `description` (text, nullable)
- `color_token` (string, default `cobalt` — semantic accent token, not arbitrary hex)
- `credits` (float, nullable)
- `max_marks` (float, nullable)
- `internal_marks_max` (float, nullable)
- `external_marks_max` (float, nullable)
- `exam_date` (date/string, nullable)
- `exam_info` (text, nullable)
- `target_marks` (float, nullable)
- `last_accessed_at` (datetime, nullable)
- `created_at`, `updated_at`

### `syllabus_units`
- `id` PK (UUID)
- `subject_id` FK -> `subjects.id` (ON DELETE CASCADE)
- `unit_number` (integer, default 1)
- `title` (string, required)
- `description` (text, nullable)
- `weightage` (float, nullable)
- `sort_order` (integer, default 0)
- `created_at`, `updated_at`

### `syllabus_topics`
- `id` PK (UUID)
- `subject_id` FK -> `subjects.id` (ON DELETE CASCADE)
- `unit_id` FK -> `syllabus_units.id` (ON DELETE CASCADE)
- `parent_topic_id` FK -> `syllabus_topics.id` (nullable — supports Chapter -> Topic -> Subtopic flexibility)
- `title` (string, required)
- `description` (text, nullable)
- `status` (`not_started` | `in_progress` | `completed` | `needs_revision`, default `not_started`)
- `sort_order` (integer, default 0)
- `last_studied_at` (datetime, nullable)
- `created_at`, `updated_at`

## 2. Document Library & Processing Engine

### `documents`
- `id` PK (UUID)
- `subject_id` FK -> `subjects.id` (nullable, ON DELETE SET NULL)
- `unit_id` FK -> `syllabus_units.id` (nullable, ON DELETE SET NULL)
- `topic_id` FK -> `syllabus_topics.id` (nullable, ON DELETE SET NULL)
- `original_filename` (string, required)
- `stored_path` (string, relative to `data/`, required)
- `mime_type` (string, required)
- `file_ext` (string, lowercase without dot, required)
- `file_size` (integer bytes, required)
- `sha256_hash` (string, indexed — duplicate detection)
- `category` (`syllabus` | `lecture_notes` | `textbook` | `reference_book` | `pyq` | `assignment` | `question_bank` | `handwritten_notes` | `presentation` | `other`, default `lecture_notes`)
- `page_count` (integer, default 0)
- `word_count` (integer, default 0)
- `chunk_count` (integer, default 0)
- `asset_count` (integer, default 0)
- `status` (`uploaded` | `queued` | `processing` | `extracting` | `chunking` | `indexing` | `completed` | `failed`)
- `progress` (integer 0–100, default 0)
- `embedding_status` (`pending` | `completed` | `skipped_no_provider` | `failed` | `stale`, default `pending`)
- `ocr_used` *(internal legacy DB column, exposed as `vision_used` in API)* (boolean, default false)
- `ocr_engine` *(internal legacy DB column, exposed as `vision_engine` in API)* (string, nullable)
- `error_message` (text, nullable)
- `warnings_json` (text/JSON array, default `[]`)
- `metadata_json` (text/JSON object, default `{}`)
- `uploaded_at`, `processed_at`, `processing_ms` (nullable int, migration `0005`), `updated_at`

### `document_pages`
- `id` PK (UUID)
- `document_id` FK -> `documents.id` (ON DELETE CASCADE)
- `page_number` (integer, 1-indexed)
- `text_content` (text, default `""`)
- `tables_json` (text/JSON array of extracted table structures)
- `preview_path` (string, nullable relative path to rendered PNG page preview)
- `extraction_method` (`vision` | `vision_pending` | `pdf_text` | `docx` | `pptx` | `spreadsheet` | `plain_text`)
- `ocr_confidence` *(internal legacy DB column, exposed as `confidence` in API)* (float, nullable)
- `has_images` (boolean, default false)
- `has_tables` (boolean, default false)
- `duration_ms` (integer, nullable — migration `0005`)
- `error_message` (text, nullable)
- UNIQUE(`document_id`, `page_number`)

### `document_assets`
- `id` PK (UUID)
- `document_id` FK -> `documents.id` (ON DELETE CASCADE)
- `page_number` (integer, nullable)
- `asset_type` (`image` | `table_snapshot` | `diagram` | `page_preview`)
- `file_path` (string, relative to `data/`)
- `mime_type` (string)
- `width`, `height` (integer, nullable)
- `caption` (text, nullable)
- `created_at`

### `document_chunks`
- `id` PK (UUID — also used as Qdrant point ID for deterministic upsert/dedup)
- `document_id` FK -> `documents.id` (ON DELETE CASCADE)
- `subject_id` (UUID, nullable, indexed)
- `unit_id` (UUID, nullable, indexed)
- `topic_id` (UUID, nullable, indexed)
- `page_number` (integer, nullable)
- `chunk_index` (integer)
- `section_title` (string, nullable)
- `chunk_type` (`text` | `table` | `equation` | `vision`)
- `content` (text, required)
- `token_estimate` (integer, default 0)
- `is_embedded` (boolean, default false)
- `embedding_model` (string, nullable)
- `created_at`
- UNIQUE(`document_id`, `chunk_index`)

### `processing_jobs`
- `id` PK (UUID)
- `document_id` FK -> `documents.id` (ON DELETE CASCADE)
- `job_type` (`ingest` | `reprocess` | `embed_only`)
- `status` (`queued` | `processing` | `extracting` | `chunking` | `indexing` | `completed` | `failed`)
- `progress` (integer 0–100)
- `stage_message` (string, nullable)
- `error_message` (text, nullable)
- `attempts` (integer, default 0)
- `started_at`, `completed_at`, `duration_ms` (nullable int — migration `0005`), `created_at`, `updated_at`

## 3. SQLite FTS5 Virtual Table

Created via migration and kept synchronized by triggers on `document_chunks` (plus programmatic rebuild utility):

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts USING fts5(
    chunk_id UNINDEXED,
    document_id UNINDEXED,
    subject_id UNINDEXED,
    content,
    section_title,
    filename,
    tokenize = 'porter unicode61'
);
```

We keep `document_chunks_fts` synchronized in `IndexingService` inside the same transaction as chunk writes/deletes so `filename` is always searchable alongside `section_title` and `content`.

## 4. Qdrant Local Vector Collections

Collection naming: `scoreos_chunks_d{dimension}` (e.g., `scoreos_chunks_d1536`, `scoreos_chunks_d768`).
- Distance metric: `Cosine`.
- Point ID: `chunk_id` (UUID string) — guarantees idempotent upserts and zero duplicates on reprocessing.
- Payload:
  - `chunk_id`, `document_id`, `subject_id`, `unit_id`, `topic_id`, `page_number`, `category`, `filename`, `section_title`, `embedding_model`.

## 5. AI Providers, Chat & Citations

### `ai_providers`
- `id` PK (UUID)
- `name` (string, required — e.g., `OpenRouter`, `NVIDIA NIM`, `Local Ollama`)
- `provider_type` (`openrouter` | `nvidia_nim` | `ollama` | `lm_studio` | `openai_compatible`)
- `base_url` (string, required — e.g., `https://openrouter.ai/api/v1`)
- `encrypted_api_key` (text, nullable — Fernet ciphertext; never returned via API)
- `api_key_hint` (string, nullable — e.g., `sk-...9f3a`)
- `chat_model` (string, nullable)
- `image_model` (string, nullable — migration `0002`)
- `ocr_model` *(legacy column retained solely for SQLite compatibility — unused)* (string, nullable — migration `0002`)
- `embedding_model` (string, nullable)
- `temperature` (float, default 0.3)
- `max_tokens` (integer, default 0 — unset/full capacity)
- `timeout_seconds` (integer, default 300)
- `is_default_chat` (boolean, default false)
- `is_default_image` (boolean, default false)
- `is_default_ocr` *(legacy column retained solely for SQLite compatibility — unused)* (boolean, default false)
- `is_default_embedding` (boolean, default false)
- `is_local` (boolean, default false)
- `is_enabled` (boolean, default true)
- `last_status` (`untested` | `connected` | `error`)
- `last_error` (text, nullable)
- `last_tested_at` (datetime, nullable)
- `created_at`, `updated_at`

### `conversations`
- `id` PK (UUID)
- `title` (string, default `New Study Session`)
- `scope_type` (`library` | `subject` | `unit` | `topic`, default `library`)
- `subject_id` FK -> `subjects.id` (nullable, ON DELETE SET NULL)
- `unit_id` FK -> `syllabus_units.id` (nullable, ON DELETE SET NULL — migration `0003`)
- `topic_id` FK -> `syllabus_topics.id` (nullable, ON DELETE SET NULL)
- `is_pinned` (boolean, default false — unlimited pins, migration `0004`)
- `created_at`, `updated_at`

### `messages`
- `id` PK (UUID)
- `conversation_id` FK -> `conversations.id` (ON DELETE CASCADE)
- `role` (`user` | `assistant` | `system`)
- `content` (text)
- `retrieval_mode` (`hybrid` | `fts5_only` | `none` | `attachment_only`, nullable)
- `retrieval_count` (integer, default 0)
- `model_used` (string, nullable)
- `provider_name` (string, nullable)
- `insufficient_context` (boolean, default false)
- `error_message` (text, nullable — also stores `"syllabus_gap_pending"` sentinel for ask-first prompts)
- `duration_ms` (integer, nullable — migration `0005`)
- `created_at`

### `message_citations`
- `id` PK (UUID)
- `message_id` FK -> `messages.id` (ON DELETE CASCADE)
- `citation_index` (integer — matches `[1]`, `[2]` in answer text)
- `document_id` FK -> `documents.id` (ON DELETE SET NULL, nullable)
- `chunk_id` (string, nullable)
- `filename` (string)
- `subject_name` (string, nullable)
- `page_number` (integer, nullable)
- `section_title` (string, nullable)
- `excerpt` (text)
- `score` (float, nullable)
- `source_type` (`hybrid` | `vector` | `keyword`)

### `message_attachments`
- `id` PK (UUID)
- `message_id` FK -> `messages.id` (ON DELETE CASCADE)
- `filename` (string)
- `mime_type` (string)
- `stored_path` (string, relative to `data/`)
- `extracted_text` (text, nullable)
- `is_image` (boolean, default false)
- `created_at`

## 6. Settings, Learner Profile Prep, Modules & Activity

### `app_settings`
- `key` PK (string)
- `value_json` (text/JSON)
- `updated_at`

Stores general appearance, base system prompt, active workspace semester preference, and onboarding completion flag.

### `learner_profile` (Prepared for Phase 2 Adaptive Engine)
- `id` PK (`default` singleton)
- `display_name` (string, default `Student`)
- `preferred_language` (string, default `English`)
- `secondary_language` (string, nullable)
- `explanation_complexity` (`beginner` | `intermediate` | `advanced` | `exam_focused`, default `intermediate`)
- `learning_pace` (`slow` | `balanced` | `fast`, default `balanced`)
- `teaching_style` (`concise` | `detailed` | `step_by_step` | `socratic` | `examples_first`, default `step_by_step`)
- `exam_orientation` (`conceptual` | `balanced` | `marks_focused`, default `balanced`)
- `observed_patterns_json` (text/JSON, default `{}` — placeholder for Phase 2)
- `updated_at`

### `module_states`
- `module_id` PK (string)
- `enabled` (boolean)
- `config_json` (text/JSON, default `{}`)
- `updated_at`

### `activity_logs`
- `id` PK (UUID)
- `event_type` (string — e.g., `subject_created`, `document_uploaded`, `document_processed`, `syllabus_updated`, `chat_started`)
- `entity_type` (string, nullable)
- `entity_id` (string, nullable)
- `subject_id` (string, nullable, indexed)
- `title` (string)
- `detail` (text, nullable)
- `created_at`
