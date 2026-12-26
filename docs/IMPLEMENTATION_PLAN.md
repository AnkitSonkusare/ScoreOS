# ScoreOS — Implementation Plan (Phase 0 & Phase 1)

## Scope

This iteration implements strictly **Phase 0 (Foundation and Architecture)** and **Phase 1 (MVP: Academic Knowledge System)** as defined in `prd.md` Section 23, plus the module registry shell for future phases.

### Included
- Local-first React + Vite + TypeScript + Tailwind CSS + shadcn/ui-pattern frontend.
- Local-first Python 3.13 + FastAPI + SQLAlchemy 2 + Alembic backend.
- SQLite primary database + SQLite FTS5 full-text search + Qdrant Local vector store (`data/indexes/qdrant`).
- Flexible academic hierarchy: Academic Years / Semesters -> Subjects -> Units -> Chapters -> Topics (UI streamlined around Semesters, Subjects, Units, Topics with database support for Chapters/Subtopics).
- Document Library with multi-file upload, drag-and-drop, grid/list views, filtering, retry/reprocess, delete, and document inspector with extracted text, page previews, and extracted assets.
- Asynchronous background document-processing pipeline supporting PDF, DOCX, PPTX, TXT, MD, PNG, JPG, JPEG, WEBP, CSV, XLSX with real progress states (`uploaded`, `queued`, `processing`, `extracting`, `chunking`, `indexing`, `completed`, `failed`) pushed via WebSocket with REST polling fallback.
- Vision-first document pipeline with automatic text fallback: every page of `PDF` (`pypdfium2`), `DOCX`/`PPTX` (optional LibreOffice or built-in Pillow renderer), `XLSX`/`CSV` (Pillow table pages), and images is converted to PNG page image(s) and sent to Vision AI; `TXT`/`MD` extract directly as UTF-8 text. If Vision is unconfigured or unavailable, PDF/DOCX/PPTX/CSV/XLSX fall back automatically to embedded text extraction.
- Hybrid RAG engine combining SQLite FTS5 (BM25) + Qdrant Local dense vector similarity via Reciprocal Rank Fusion (RRF), metadata filtering (subject, unit, topic, doc category), context assembler with token budget, and source citation formatter.
- Provider-independent AI integration layer supporting any OpenAI-compatible API (OpenRouter, NVIDIA NIM, Ollama, LM Studio, custom endpoints), encrypted local API-key storage, connection testing, task-based model assignment (chat & embeddings), and SSE streaming responses.
- Integrated Academic AI Chat with conversations (create, rename, delete), scope selection (entire library, subject, topic), streaming Markdown/KaTeX/code/table rendering, image and file attachments, copy, regenerate, inline citations, and source inspector drawer.
- Learn workspace (phase-1 MVP study companion jumping directly into subject/topic grounded notes, syllabus checklist, and scoped AI session).
- Module Manager displaying the core system plus registered future module slots (`pyq_intelligence`, `exam_simulator`, `answer_evaluation`, `mistake_memory`, `marks_analytics`, `marks_prediction`, `smart_revision`, `study_planner`, `knowledge_graph`, `pdf_studio`, `viva_preparation`, `formula_lab`, `flashcards`, `learning_analytics`, `research_assistant`) with real activation metadata and honest "Planned" status.
- Comprehensive Settings: General (theme, appearance, accent preference), AI Providers (CRUD, test connection, defaults, embeddings, explicit external-API privacy notice), Storage (data dirs, DB stats, disk usage, integrity check, backup download, full reindex), Academic Preferences (language, explanation complexity, learning pace, teaching style, base system prompt).

### Explicitly Excluded (Future Phases)
- PYQ parsing, clustering, analytics, and test generation (Phase 3).
- Full Exam Simulator and timer-based assessments (Phase 4).
- Answer-sheet evaluation and Mistake Memory (Phase 5).
- Marks prediction / what-if SGPA analytics (Phase 5).
- Adaptive learner engine mastery updates, Smart Revision SM-2, Study Planner, Knowledge Graph, PDF Studio generation (Phases 2, 6, 7).
- Multi-user auth, cloud sync, remote DB hosting.

---

## Execution Milestones

| Step | Milestone | Key Deliverables |
|---|---|---|
| 1 | Documentation | `IMPLEMENTATION_PLAN.md`, `ARCHITECTURE.md`, `DATABASE_SCHEMA.md`, `API_DESIGN.md` |
| 2 | Backend Foundation | FastAPI app factory, settings, SQLite/WAL, SQLAlchemy models, Alembic initial migration, FTS5 virtual table triggers, ModuleRegistry, secret store, logging without secret leakage |
| 3 | Processing & RAG | File validator, safe storage, parsers (PDF/DOCX/PPTX/TXT/MD/CSV/XLSX/Images), Vision AI reader + text fallback, chunker, Qdrant Local adapter, embedding client, hybrid RRF retriever, background job queue & WebSocket broadcaster |
| 4 | AI & Chat API | OpenAI-compatible provider adapter, connection tester, prompt builder with untrusted-document prompt-injection guard, SSE streaming chat endpoint, attachments, citation storage |
| 5 | Frontend Foundation | Vite + React 18/19 + TS + Tailwind v4 + CSS design tokens (light default + dark), Motion, Zustand, TanStack Query, React Router, reusable UI primitives, collapsible sidebar & top bar shell, global search command palette |
| 6 | Core Views | Dashboard (real DB stats + onboarding empty state + Recharts processing/coverage visuals), Academic Workspace & Subject Detail (Overview, Syllabus, Resources, Topics, Activity), Document Library (drag-drop upload, grid/list, filters, detail drawer, page preview) |
| 7 | Learning, Chat, Modules, Settings | Learn view, AI Chat workspace (Markdown, KaTeX, code highlight, tables, scope selector, attachments, source drawer), Module Manager, Settings (4 tabs), onboarding flow |
| 8 | Verification & Polish | Pytest backend suite (upload → extract → chunk → FTS5 → hybrid retrieve → AI mock stream → restart persistence), Vitest frontend tests, TypeScript check, production build, live browser visual/functional inspection |

---

## Technical Challenges & Decisions

1. **Python Version Compatibility**: We use **Python 3.13** inside `backend/.venv` via `uv` for reliable binary wheels (`pypdfium2`, `qdrant-client`, `numpy`, `pillow`, `opencv-python-headless`, `cryptography`).
2. **Vision-First Extraction & Automatic Text Fallback**: All visual/office resource pages are rendered to PNG images locally (via `pypdfium2`, Pillow, or optional LibreOffice) and interpreted by the user's configured Vision AI model — falling back automatically to embedded text extraction when Vision is unconfigured or unavailable. The optional offline embedding engine (`fastembed`) lives strictly in `backend/requirements-optional.txt` and installs in one click from Settings.
3. **No Embeddings Configured**: Users may run ScoreOS before configuring an embedding model. In that case, documents still process completely to `completed` with full **SQLite FTS5** keyword indexing, and `embedding_status` explicitly reports `skipped_no_provider` (never faked!). When an embedding provider is later configured, users can trigger a one-click reindex/embed job to populate Qdrant Local.
4. **Qdrant Local Single-Process Locking**: `QdrantClient(path=...)` locks the local directory per process. We manage a singleton client initialized inside FastAPI's lifespan and cleanly closed on shutdown. Test suites pass an isolated temporary directory path.
5. **Secret Storage**: API keys are encrypted at rest with Fernet (`cryptography`) using a master key stored in Windows Credential Manager (`keyring` if available) or a git-ignored `data/config/secret.key` with restricted permissions. API responses return only `has_api_key: true` and a masked preview (e.g., `sk-...9a2f`), never plaintext secrets.
6. **Untrusted Document Handling**: Retrieved document chunks are delimited inside `<retrieved_context>` tags with explicit system instructions treating document text purely as reference data, never executable instructions (per PRD Section 22).
7. **Windows PowerShell Compatibility**: Scripts (`scripts/start.ps1`, `scripts/dev.ps1`) use native PowerShell syntax, and all paths inside the backend use `pathlib.Path` with traversal protection.
8. **3D-Inspired Productivity Aesthetic**: Layered neutral surfaces (`--surface-canvas`, `--surface-panel`, `--surface-elevated`), hairline specular highlights, subtle ambient multi-stop shadows, calibrated hover elevation via CSS transitions and Motion, while keeping reading canvases flat, crisp, and high-contrast. Zero heavy WebGL/Three.js.
