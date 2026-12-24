# ScoreOS

**Learn Smarter. Understand Deeper. Score Higher.**

ScoreOS is a **local-first, open-source Academic Operating System** built for students who want a single fast workspace for organizing subjects, syllabi, uploaded study resources, hybrid search, and citation-grounded AI study chat — running directly on your own computer.

This repository ships the **Base Version (Phase 0 & Phase 1)** from [`prd.md`](./prd.md), with future Phase 3–7 modules declared honestly as roadmap slots in the Module Manager.

---

## What's Included (Base Version)

- **Academic Dashboard** — Real SQLite metrics (subjects, documents, indexed chunks, topics), onboarding checklist for fresh installs, recent resources, processing queue, and library breakdown.
- **Academic Workspace** — Semesters, subjects (credits, marks, exam dates), and editable syllabus units & topics with completion tracking. Linked directly with AI Chat history and topic progress.
- **Document Library & Smart Hybrid Engine** — Multi-file drag-and-drop upload (`PDF`, `DOCX`, `PPTX`, `TXT`, `MD`, `PNG`, `JPG`, `JPEG`, `WEBP`, `CSV`, `XLSX`), SHA-256 deduplication, grid/list views, filters, reprocessing, RFC 5987 safe downloads, and a page/chunk/asset Inspector Drawer with full KaTeX math rendering.
  - **Vision AI for visual/office resources + direct TXT/MD extraction**: Every page of `PDF` (`pypdfium2`), `DOCX`/`PPTX` (optional LibreOffice or built-in Pillow renderer with embedded images & tables), `XLSX`/`CSV` (paginated Pillow tables), and images is converted into PNG page image(s) and sent to your configured Vision AI model (3-page parallel cloud processing; 1 worker for local Ollama/LM Studio) with live SSE streaming and `60s` stall-retry (`300s` total budget). Plain `TXT`/`MD` files extract directly as UTF-8 text (zero Vision calls, exact code/LaTeX preserved).
  - **Process timings & Stop All**: Persisted extraction/chunk/chat durations and a **Stop All Processes** control in Settings.
- **Strong Local Hybrid RAG** —
  - Contextual embeddings (`[File | Subject | Section | Page]` prepended) in **Qdrant Local** + two-tier **SQLite FTS5** (`AND` first, relaxed `OR` fallback, English + Hinglish stopwords, math symbol normalization like `∪`, `∫`, `⇒`).
  - Reciprocal Rank Fusion (RRF) with heading/phrase/term-coverage reranking, adaptive per-document diversity, calibrated low-confidence rejection, and cross-page sentence continuity.
  - **Optional 100% offline embeddings**: `intfloat/multilingual-e5-small` (~118 MB ONNX, 384-dim, 100+ languages) downloadable in one click from **Settings → AI Providers** when `fastembed` is installed.
- **Grounded AI Study Chat** —
  - Provider-independent OpenAI-compatible gateway (OpenRouter, NVIDIA NIM, Gemini, OpenAI, Anthropic-compatible, Groq, DeepSeek, Mistral, Ollama, LM Studio, or any custom URL) with automatic model dropdown fetching and encrypted local key storage.
  - **Fast / Reasoning** toggle in the chat bar, smooth `rAF`-throttled streaming, unlimited pinned chats, empty-chat auto-cleanup (>30 min), compact `[1]` inline citation pills with hover previews, and a toggleable Sources drawer.
  - **Syllabus-Gap Ask-First Flow**: When you ask about a syllabus topic missing from your uploaded notes, ScoreOS pauses and asks whether to teach it using **AI Knowledge**, **AI + Web Search** (zero-key opt-in DuckDuckGo search), or skip.
  - **Save as note**: One-click button saves any useful AI explanation straight into your Library as an indexed Markdown note.
- **Global Search (`Ctrl+K`)** — Instant search across subjects, syllabus topics, document titles, and **inside your indexed notes** via FTS5.
- **Module Manager & Local Settings** — Light & Dark themes, learner preferences, storage metrics, SQLite integrity check, backup creation/deletion, Delete All Data confirmation flow, and **Stop All Processes**.

---

## Quick Start

### Option 1 — One-Click Setup (Recommended)

**Windows (PowerShell or double-click `scripts\setup.bat`):**
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -Start
```

**macOS / Linux:**
```bash
chmod +x scripts/setup.sh scripts/start.sh
./scripts/setup.sh
./scripts/start.sh
```

Open **http://127.0.0.1:8000** in your browser. FastAPI serves both the API and the compiled frontend from one lightweight process!

### Option 2 — Docker Compose

```bash
docker compose up --build
```

Open **http://127.0.0.1:8000**. All documents, SQLite databases, Qdrant vectors, and encrypted settings persist inside `./data`.

### Option 3 — Development Mode (Two Terminals)

```powershell
# Backend (run WITHOUT --reload on Windows to avoid uvicorn reload deadlocks)
backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# Frontend (hot reload)
npm --prefix frontend run dev
```

Open **http://localhost:5173** (API docs at **http://127.0.0.1:8000/docs**).

---

## Configuring AI Providers

ScoreOS works without any API key for organizing subjects, uploading documents, and keyword searching (`SQLite FTS5`). To enable Vision parsing and AI Chat:

1. Open **Settings → AI Providers → Add Provider**.
2. Choose a preset (OpenRouter, Gemini, Groq, OpenAI, NVIDIA NIM, DeepSeek, Mistral, Ollama, LM Studio, or Custom OpenAI-Compatible) and paste your API key.
3. Click **Fetch Models** to populate the dropdowns and assign default slots for **Text**, **Vision**, and/or **Embeddings**.
4. *(Optional)* To run embeddings 100% offline on a low-end PC, install `fastembed>=0.6.0` (see [`backend/requirements-optional.txt`](./backend/requirements-optional.txt)) and click **Download Offline Embeddings** in **Settings → AI Providers**.

---

## Future Roadmap (Coming in Later Releases)

These modules appear as **Planned** slots inside the Module Manager and are **not** active in the base version:

| Module | Phase | Description |
| --- | :---: | --- |
| **PYQ Intelligence** | Phase 3 | Extract previous-year papers, detect repeated questions, and map marks weightage |
| **Exam Simulator** | Phase 4 | Timed mock examinations from syllabus units, PYQs, and marking schemes |
| **Answer Evaluation** | Phase 5 | Rubric-driven grading for typed and handwritten answers |
| **Mistake Memory** | Phase 5 | Track conceptual errors, sign mistakes, and missing keywords with drills |
| **Marks Analytics** | Phase 5 | Track internal, mid-sem, practical, and end-sem scores with SGPA/CGPA rules |
| **Marks Prediction** | Phase 5 | Confidence-bounded score range estimates and what-if simulations |
| **Smart Revision** | Phase 6 | Spaced-repetition flashcards, active recall, and formula sheets |
| **Study Planner** | Phase 6 | Adaptive daily/weekly study schedules with backlog recovery |
| **Knowledge Graph** | Phase 6 | Interactive concept graph linking prerequisites, topics, notes, and PYQs |
| **PDF Studio** | Phase 7 | Long-form PDF note/guide generator with LaTeX and layout validation |

---

## Security & Privacy

- Local-first: binds to `127.0.0.1` by default; no account or telemetry required.
- API keys are Fernet-encrypted at rest (`data/config/secret.key`), redacted from logs, and never returned in plaintext.
- Backups exclude `secret.key`.
- See [`SECURITY.md`](./SECURITY.md) and [`CONTRIBUTING.md`](./CONTRIBUTING.md) for details.

## Documentation

- [`docs/IMPLEMENTATION_PLAN.md`](./docs/IMPLEMENTATION_PLAN.md)
- [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md)
- [`docs/DATABASE_SCHEMA.md`](./docs/DATABASE_SCHEMA.md)
- [`docs/API_DESIGN.md`](./docs/API_DESIGN.md)

## Tests & RAG Evaluation

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests -v
backend\.venv\Scripts\python.exe -m pytest backend\tests\eval_rag.py -v -s
npm --prefix frontend run build
npm --prefix frontend test
```

## License

MIT — see [`LICENSE`](./LICENSE).
