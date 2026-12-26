# ScoreOS — System Architecture

## 1. High-Level Overview

ScoreOS is a **single-user, local-first Academic Operating System** running two cleanly separated local processes during development (and able to serve the compiled frontend from FastAPI in production builds):

- **Frontend (`frontend/`)**: React + TypeScript + Vite SPA communicating exclusively via REST (`/api/v1/...`), SSE (`POST /api/v1/chat/conversations/{id}/messages/stream`), and WebSocket (`/api/v1/ws/events`). When `frontend/dist` is built, FastAPI serves the SPA directly on `http://127.0.0.1:8000` (single-server mode, `SCOREOS_SERVE_FRONTEND=true`).
- **Backend (`backend/`)**: FastAPI modular monolith owning SQLite (`data/database/scoreos.db`), SQLite FTS5 keyword index, Qdrant Local vector store (`data/indexes/qdrant`), local document vault (`data/uploads`, `data/extracted_assets`, `data/processed`), secret encryption, async processing queue, hybrid RAG pipeline, and AI provider gateway.

No external cloud account, remote database, Docker daemon, or microservice cluster is required.

```text
┌──────────────────────────────────────────────────────────────────────┐
│                     Frontend (React + Vite + TS)                     │
│  App Shell · Design Tokens · Module Registry UI · Motion · Recharts  │
│  Zustand (UI/theme/sidebar) · TanStack Query (server cache & sync)   │
└───────────────┬──────────────────────┬───────────────────────┬───────┘
                │ REST (JSON/Multipart)│ SSE (AI Streaming)    │ WS (Job Status)
┌───────────────▼──────────────────────▼───────────────────────▼───────┐
│                      Backend (FastAPI / Python 3.13)                 │
│  api/v1/routers  →  services/  →  repositories/  →  SQLAlchemy ORM   │
│                                                                      │
│  ┌──────────────────┐  ┌──────────────────┐  ┌────────────────────┐  │
│  │ Document Engine  │  │ Hybrid RAG Core  │  │ AI Provider Layer  │  │
│  │ • Validators     │  │ • Chunker        │  │ • OpenAI-Compat    │  │
│  │ • Parsers        │  │ • Embed Client   │  │ • OpenRouter/NIM   │  │
│  │ • Vision Reader  │  │ • Qdrant Adapter │  │ • Ollama/LM Studio │  │
│  │ • Asset Store    │  │ • FTS5 BM25      │  │ • Secret Store     │  │
│  │ • Async Worker   │  │ • RRF Fusion     │  │ • Prompt Guard     │  │
│  └──────────────────┘  └──────────────────┘  └────────────────────┘  │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │ Module Registry (Core + Phase 2–7 Extensible Plugin Slots)     │  │
│  └────────────────────────────────────────────────────────────────┘  │
└───────────────┬──────────────────────┬───────────────────────┬───────┘
                │                      │                       │
      ┌─────────▼─────────┐  ┌─────────▼─────────┐   ┌─────────▼─────────┐
      │ SQLite + FTS5     │  │ Qdrant Local      │   │ Local Filesystem  │
      │ data/database/    │  │ data/indexes/     │   │ data/uploads/     │
      │ scoreos.db        │  │ qdrant/           │   │ extracted_assets/ │
      └───────────────────┘  └───────────────────┘   └───────────────────┘
```

## 2. Backend Module Layout (`backend/app/`)

- `core/`: Settings (`pydantic-settings`), paths initialization, structured logging with secret redaction, secret encryption manager (`Fernet` + optional `keyring`), custom exception handlers, WebSocket event hub.
- `database/`: SQLAlchemy 2.0 engine (SQLite WAL mode, foreign keys ON), session dependency, base declarative model, FTS5 bootstrap & sync helpers, SQLite integrity check & backup helpers.
- `models/`: ORM entities (`Subject`, `Semester`, `SyllabusUnit`, `SyllabusTopic`, `Document`, `DocumentPage`, `DocumentAsset`, `DocumentChunk`, `ProcessingJob`, `AIProviderConfig`, `Conversation`, `Message`, `MessageCitation`, `Attachment`, `AppSetting`, `LearnerProfile`, `ActivityLog`, `ModuleState`).
- `schemas/`: Strict Pydantic v2 request/response schemas with explicit separation of internal vs. public fields (API keys are never serialized).
- `repositories/`: Data-access helpers encapsulating complex queries, filters, counts, and FTS5 operations.
- `services/`: Business orchestration (`SubjectService`, `SyllabusService`, `DocumentService`, `SearchService`, `ChatService`, `ProviderService`, `SettingsService`, `StorageService`, `DashboardService`, `ActivityService`).
- `document_processing/`:
  - `validators.py`: Extension allowlist, MIME sniffing sanity check, size limit, SHA-256 content hash for deduplication, safe filename sanitization.
  - `parsers/`: Vision-first rendering pipeline with automatic text fallback: `PDFParser` (`pypdfium2` renders every PDF page to PNG and preserves embedded text fallback via `get_textpage()`), `OfficeParser` (`DOCX`/`PPTX` optionally converted via LibreOffice `soffice` when installed, or built-in Pillow page/slide renderer preserving embedded text & tables as fallback), `TextParser` (`TXT`/`MD` extracted directly as UTF-8 text; `CSV`/`XLSX` paginated to PNG table images with Markdown table fallback), `ImageParser` (`PNG`/`JPG`/`WEBP` via Vision AI), and shared `page_renderer.py` executing parallel Vision AI across visual/office pages (3 concurrent cloud pages; 1 for local Ollama/LM Studio; SSE streaming with `60s` stall-retry / `300s` budget).
  - `chunking/`: `SemanticChunker` preserving page references, section headers, tables, equations, Vision outputs, and cross-page sentence continuity carryover.
  - `indexing/`: `IndexingService` coordinating atomic SQLite chunk writes, FTS5 sync, contextual embedding headers (`[File | Subject | Section | Page]`), and Qdrant upsert/delete/payload-sync strictly keyed by `chunk_id`.
  - `worker.py`: `ProcessingQueue` backed by `asyncio` worker + SQLite `processing_jobs` table. On restart, stale in-flight jobs (`processing`, `extracting`, `chunking`, `indexing`) are safely marked `queued` and resumed automatically.
- `rag/`:
  - `embeddings/`: `EmbeddingClient` (URL normalization + retry/backoff on transient 429/5xx) plus optional offline `fastembed` (`intfloat/multilingual-e5-small`, ~118 MB ONNX, 384-dim, 100+ languages).
  - `vector_store.py`: `QdrantLocalAdapter` handling collection lifecycle dynamically by embedding dimension, thread-safe payload updates (`update_document_payload`, `clear_filter_field`), and alias fallback.
  - `retrievers/`: Two-tier `FTS5Retriever` (English + Hinglish stopwords, math symbol normalization, strict `AND` first with relaxed `OR` fallback, `section_title` boost), `VectorRetriever` (Qdrant cosine similarity with payload filters), and `HybridRetriever` merging via Reciprocal Rank Fusion (RRF), term-coverage/heading/phrase reranking, and calibrated low-confidence detection.
  - `context/`: `ContextAssembler` enforcing token budgets, adaptive source diversity across documents, untrusted-data framing, and numbered citation markers `[1]`, `[2]`, etc.
- `ai/`:
  - `providers/`: `OpenAICompatibleAdapter` using `httpx.AsyncClient` for chat streaming (SSE parsing), non-streaming completion, model listing (`/models`), embeddings, and vision image payloads (`data:` base64). Supports OpenRouter, NVIDIA NIM, Ollama, LM Studio, and custom endpoints without hardcoding any provider or model.
  - `routing/`: `ModelRouter` resolving active chat provider/model and active embedding provider/model from DB configuration.
  - `prompts/`: Configurable base academic tutor prompt, language/complexity/pace directives, grounding rules, and prompt-injection defense rules.
- `modules/`: `ModuleRegistry` & `ModuleManifest` dataclass declaring `id`, `name`, `description`, `category`, `phase`, `version`, `enabled`, `core`, `implemented`, `route`, `icon`, `dependencies`, `capabilities`. Future modules live logically under `modules/<module_id>/` and can plug in routes and UI views without modifying core routing logic.
- `api/v1/`: Thin FastAPI routers wired cleanly to services.

## 3. Frontend Module Layout (`frontend/src/`)

- `styles/tokens.css`: Full semantic design token system (light default + dark mode) for backgrounds, surfaces, borders, text, accents (cobalt + muted teal), semantic states, shadows, 3D elevation layers, radii, spacing, and typography.
- `styles/globals.css`: Tailwind v4 setup, base typography (`Inter` / `Geist` fallback stack + `JetBrains Mono`), subtle scrollbars, KaTeX styles, refined 3D surface utilities (`.surface-raised`, `.surface-glass`, `.surface-inset`, `.card-interactive`).
- `components/ui/`: Reusable accessible UI primitives inspired by shadcn/ui (Button, Input, Textarea, Select, Dialog/Modal, Drawer/Sheet, Badge, Card, Tabs, Skeleton, Tooltip, Dropdown, Toast notifications, ConfirmDialog, ProgressBar, EmptyState).
- `components/common/`: `ErrorBoundary`, `PageHeader`, `GlobalSearchModal` (`Ctrl+K`), `ThemeToggle`, `StatusBadge`, `BrandLogo`, `FileTypeIcon`.
- `layouts/AppShell.tsx`: Floating liquid-glass top navigation dock, quick-search trigger (`Ctrl+K` including full-text note content hits), theme toggle, settings shortcut, global process activity toast & flowchart modal, and responsive main viewport.
- `modules/` (feature-based):
  - `dashboard/`
  - `workspace/` (Subjects list, Subject Workspace tabs: Overview, Syllabus, Resources, Topics, Chats, Activity)
  - `library/` (Upload dropzone, grid/list browser, filters, Document Inspector drawer with KaTeX-formatted extracted pages, chunks, assets, timings, and reprocess action)
  - `chat/` (Minimal study rail with unlimited pins, Library/Subject/Unit/Topic scope selector, Fast/Reasoning toggle, `rAF`-throttled streaming, compact `[1]` inline citations + hover cards, Export PDF via print-ready light-mode iframe, syllabus-gap ask-first prompts, and Save as Note)
  - `modules-manager/` (Module Manager reading live manifests from backend registry)
  - `settings/` (General + Stop All Processes, AI Providers w/ auto-fetched model dropdowns & 1-click offline embeddings download, Storage & Backup + Delete All Data, Academic Preferences)

## 4. Module Registry Design

Every module (core or future) declares a manifest:

```python
class ModuleManifest(BaseModel):
    id: str
    name: str
    description: str
    category: Literal["core", "intelligence", "assessment", "analytics", "productivity"]
    phase: int
    version: str
    is_core: bool = False
    is_implemented: bool = False
    default_enabled: bool = False
    nav_entry: NavEntry | None = None
    dependencies: list[str] = []
    routes: list[str] = []
    capabilities: list[str] = []
```

Persisted enable/disable states live in `module_states` table in SQLite. Core modules cannot be disabled. Unimplemented future modules display honest development status (`Planned · Phase N`) and cannot falsely claim active functionality.

## 5. Key Data Flows

### Document Ingestion Flow
`POST /api/v1/documents/upload` → Validate ext/size/MIME → Compute SHA-256 (dedup check) → Save original to `data/uploads/{doc_id}/{safe_name}` → Create `documents` (`uploaded`) + `processing_jobs` (`queued`) → Emit WS event → Background worker runs: `processing` → `extracting` (Vision AI on rendered page images, with automatic embedded-text fallback if Vision is unconfigured/unavailable) → `chunking` (semantic chunks w/ page refs) → `indexing` (FTS5 sync + optional embeddings/Qdrant upsert) → `completed` (or `failed` with actionable error message).

### Hybrid RAG Chat Flow
User submits message (+ optional attachments + scope: library / subject / topic) → Persist user message & attachments → Assemble query from prompt + subject/topic context → `HybridRetriever`: FTS5 BM25 + Qdrant dense search (when embedding provider ready & chunks embedded) → Reciprocal Rank Fusion → Filter by min relevance / token budget → `ContextAssembler` builds numbered `<retrieved_context>` block → `OpenAICompatibleAdapter` streams completion tokens via SSE → Frontend renders incrementally → Backend stores complete assistant message + `message_citations` rows linking exact `document_id`, `chunk_id`, `page_number`, and snippet → User clicks citation chip to open exact page/chunk in Source Inspector.

## 6. Security & Privacy Architecture

- API keys encrypted at rest; redacted from logs and never returned in API responses.
- Local bind defaults to `127.0.0.1`.
- Uploaded filenames are sanitized; storage paths resolved strictly inside `data/uploads/`.
- Prompt-injection mitigation separates system instructions from untrusted `<retrieved_context>`.
- External API disclosure banner clearly communicates when retrieved chunks leave the local machine to a user-configured external endpoint.
- SQLite uses parameterized SQLAlchemy queries and sanitized FTS5 query escaping.
