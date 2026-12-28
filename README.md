<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/branding/ScoreOS_darklogo.png" />
  <source media="(prefers-color-scheme: light)" srcset="./docs/branding/ScoreOS_lightlogo.png" />
  <img alt="ScoreOS Logo" src="./docs/branding/ScoreOS_lightlogo.png" width="92" />
</picture>

# ScoreOS

**Learn Smarter. Understand Deeper. Score Higher.**

A **local-first, open-source Academic Operating System** that turns your syllabi, lecture PDFs, slides, spreadsheets, and handwritten notes into a private, searchable study desk with citation-grounded AI chat — running right on your own computer.

<p>
  <a href="./LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-1E4ED8.svg?style=flat-square" /></a>
  <img alt="Local First" src="https://img.shields.io/badge/Privacy-100%25%20Local--First-0D736B.svg?style=flat-square" />
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%E2%80%933.13-3776AB.svg?style=flat-square&logo=python&logoColor=white" />
  <img alt="React 19" src="https://img.shields.io/badge/Frontend-React%2019%20%2B%20TypeScript-3178C6.svg?style=flat-square&logo=react&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/Backend-FastAPI%20%2B%20SQLite%20%2B%20Qdrant-009688.svg?style=flat-square&logo=fastapi&logoColor=white" />
  <a href="./CONTRIBUTING.md"><img alt="PRs Welcome" src="https://img.shields.io/badge/PRs-welcome-111827.svg?style=flat-square" /></a>
</p>

<p>
  <a href="#-part-1-setup-guide-no-coding-experience-needed"><strong>Setup Guide</strong></a> ·
  <a href="#-part-2-user-guide"><strong>User Guide</strong></a> ·
  <a href="#-part-3-how-scoreos-works-technical"><strong>How It Works</strong></a> ·
  <a href="#-roadmap-planned-modules"><strong>Roadmap</strong></a> ·
  <a href="#-security--privacy"><strong>Privacy</strong></a> ·
  <a href="./CONTRIBUTING.md"><strong>Contribute</strong></a>
</p>

<br />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/screenshots/home-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="./docs/screenshots/home-light.png" />
  <img alt="ScoreOS Home Screen — Local-First Academic Operating System" src="./docs/screenshots/home-light.png" width="100%" />
</picture>

<sub><em>ScoreOS adapts automatically to light and dark modes (Porcelain Glass &amp; Midnight Sapphire). Toggle anytime from the top dock.</em></sub>

</div>

---

## Why ScoreOS?

Most AI study tools upload all your files to someone else's cloud, lose track of your syllabus, or give answers without telling you which page they came from.

**ScoreOS keeps everything on your laptop:**

- **Private by default** — Your notes, databases, and encrypted API keys stay inside a local folder (`./data`). No sign-up, no tracking, no subscriptions.
- **Useful even without AI** — Create subjects, import syllabi, upload documents, and search inside your notes offline using built-in keyword search.
- **Built for real college study** — Handles equations (LaTeX), diagrams, tables, handwritten notes, scanned PDFs, and syllabus checklists cleanly.
- **Honest answers with citations** — AI answers cite exact page numbers with compact `[1]` pills and hover previews instead of inventing facts.
- **Works with any AI provider** — Plug in free or paid API keys (OpenRouter, Gemini, Groq, NVIDIA NIM, OpenAI, Mistral, DeepSeek) or run 100% offline with Ollama / LM Studio.

> **Version note:** This repository ships **Phase 0, Phase 1, Phase 2 & Phase 3** — Academic Workspace, Syllabus Import, Document Library, Local Hybrid RAG, AI Study Chat, **Adaptive AI Learning Agent**, **Usage & Tokens History**, **PYQ Exam Coach** (9-engine modular backend, 4 focused tabs: *Study Plan*, *Repeated Questions*, *Question Bank*, and *Papers & Fixes*, generalized optional-choice marks analyzer, single-paper support, optional claim-checked *1-Minute Game Plan*, and AI Chat PYQ retrieval), Settings, and Module Manager. Advanced Phase 4–6 modules appear honestly as **Planned** slots in the Module Manager (see [Roadmap](#-roadmap-planned-modules)).

---

## 🚀 Part 1: Setup Guide (No Coding Experience Needed)

Follow these simple steps once. After setup finishes, opening ScoreOS takes **one command or double-click**.

### Step 1 — Install Two Free Tools

You need **Python** and **Node.js** installed on your computer. Download both from their official sites:

| Tool | Version | Official Download | Important Note |
| :--- | :--- | :--- | :--- |
| **Python** | **3.12** *(3.11–3.13 supported)* | [python.org/downloads](https://www.python.org/downloads/) | **Windows:** Check **"Add Python to PATH"** at the bottom of the first installer screen! |
| **Node.js** | **24 LTS** *(22.22.2+ supported)* | [nodejs.org](https://nodejs.org/) | Choose the **LTS** button and click Next through the installer. |

> **Tip:** To check if they installed properly, open **Terminal** (macOS/Linux) or **Command Prompt / PowerShell** (Windows) and type:
> ```text
> python --version
> node --version
> ```
> You should see numbers like `Python 3.12.x` and `v24.x.x`. *(On macOS/Linux, try `python3 --version`.)*

---

### Step 2 — Download ScoreOS

**Option A — Easiest (no Git needed):**
1. Click the green **`<> Code`** button at the top of this GitHub page.
2. Click **`Download ZIP`**.
3. Right-click the downloaded `.zip` file and **Extract All** to a simple folder — for example `C:\ScoreOS` on Windows or `~/ScoreOS` on macOS/Linux.

**Option B — Using Git:**
```bash
git clone https://github.com/AnkitSonkusare/ScoreOS.git
cd ScoreOS
```

---

### Step 3 — Run One-Click Setup

ScoreOS installs everything it needs into its own isolated folder (`backend/.venv` and `frontend/node_modules`) so it won't clutter your computer, builds the web app, and launches it for you.

#### 🪟 Windows
**Easiest:** Open the `scripts` folder inside ScoreOS and **double-click `setup.bat`**.

Or run this in **PowerShell** inside the ScoreOS folder:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -Start
```

#### 🍎 macOS / 🐧 Linux
Open **Terminal** inside the ScoreOS folder and run:
```bash
chmod +x scripts/setup.sh scripts/start.sh
./scripts/setup.sh
./scripts/start.sh
```

Wait 2–4 minutes on the first run while packages download. Once ready, your browser opens automatically to:

### 👉 **`http://127.0.0.1:8000`**

> *(Prefer Docker? Just run `docker compose up --build` and open `http://127.0.0.1:8000`. All data persists in `./data`.)*

---

### Step 4 — How to Start ScoreOS Next Time

You do **not** need to run setup again. Just launch the app:

- **Windows:** Double-click `scripts\start.bat` **or** run:
  ```powershell
  backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
  ```
- **macOS / Linux:**
  ```bash
  ./scripts/start.sh
  ```

Keep that small terminal window open while studying. Close it anytime to turn ScoreOS off — all your subjects, notes, and chats stay saved automatically.

---

### Step 5 — *(Optional)* Connect an AI Provider

ScoreOS works offline out of the box for subjects, syllabus organizing, document uploads, and keyword search. To unlock **AI Study Chat** and **Vision AI** (for reading scanned PDFs, diagrams, equations, and screenshots):

1. Click **Settings → AI Providers → Add Provider**.
2. Pick a provider preset from the dropdown:
   - **OpenRouter** *(great for trying free & multi-brand models with one key)*
   - **Google Gemini**
   - **Groq** *(ultra-fast chat models)*
   - **NVIDIA NIM**
   - **OpenAI / Anthropic-compatible / DeepSeek / Mistral**
   - **Ollama / LM Studio** *(100% offline local AI on your own GPU/CPU)*
   - **Custom OpenAI-Compatible URL**
3. Paste your API key (stored encrypted on your laptop — never shared).
4. Click **Fetch Models** to automatically load the available model dropdowns.
5. Assign your defaults for:
   - **Text (Chat)** — answers your study questions
   - **Vision (Images & Pages)** — reads PDFs, slides, diagrams, handwritten notes, and pasted syllabus images
   - **Embeddings** — powers meaning-based smart search *(optional)*
6. *(Optional — Recommended for low-end PCs)* Under **Embeddings**, click **Download Offline Embeddings**. ScoreOS automatically installs `fastembed` and downloads `intfloat/multilingual-e5-small` (~118 MB, 100+ languages) with a live progress popup so semantic search works **100% offline forever**.

---

<details>
<summary><strong>🛠️ Troubleshooting (Common First-Time Issues)</strong></summary>

- **`python` is not recognized (Windows):** Re-run the Python 3.12 installer, choose **Modify** or **Repair**, and make sure **"Add Python to PATH"** is checked. Restart your terminal afterward.
- **Microsoft Store opens when typing `python`:** Install Python 3.12 from [python.org/downloads](https://www.python.org/downloads/) instead — `setup.ps1` automatically skips the Microsoft Store stub.
- **Browser shows "Unable to connect" right after starting:** Wait 5–10 seconds for the backend window to print `Uvicorn running on http://127.0.0.1:8000`, then refresh.
- **`Address already in use` (port 8000):** Another ScoreOS window is already running. Close the old terminal window or visit `http://127.0.0.1:8000` directly.
- **Ubuntu/Debian `venv` error during setup:** Run `sudo apt install python3-venv` and re-run `./scripts/setup.sh`.
- **A document upload seems stuck:** Open **Settings → General → Stop All Processes** to cancel active jobs cleanly, then click **Reprocess** inside the Document Library.

</details>

---

## 📖 Part 2: User Guide

### Navigating ScoreOS — The Top Floating Dock

Everything lives inside one clean floating glass bar at the top of the screen:

| Button | Shortcut | Where It Takes You |
| :--- | :--- | :--- |
| **ScoreOS Logo** | — | Permanent **Home** page (overview, setup status & roadmap) |
| **Dashboard** | `Alt + 1` | Student-focused daily study desk |
| **Workspace** | `Alt + 2` | Semesters, subjects, exam dates & syllabus units/topics |
| **Library** | `Alt + 3` | Upload, filter, inspect & manage all study files |
| **AI Chat** | `Alt + 4` | Grounded study chat with citations & PDF export |
| **Modules** | — | Core active modules & future roadmap slots |
| **Settings** | — | Theme, AI providers, fallbacks, storage, backups & Stop All |
| **`⌘K` Search** | `Ctrl + K` | Instant omni-search across every subject, note, chat & setting |
| **`+ New`** | — | Quick create Subject, upload Documents, or start AI Chat |
| **Moon / Sun** | — | Switch smoothly between Light and Dark glass themes |

---

### 1. Home Page — Light & Dark Themes

Clicking the **ScoreOS logo** from anywhere brings you back to the Home overview, displaying your live local vault counts, setup checklist (which automatically checks off completed steps), core capabilities, processing pipeline, and upcoming modules.

<table>
  <tr>
    <td width="50%" align="center">
      <img alt="ScoreOS Home Page — Light Mode" src="./docs/screenshots/home-light.png" />
      <br /><sub><strong>Light Mode</strong> (Porcelain Glass)</sub>
    </td>
    <td width="50%" align="center">
      <img alt="ScoreOS Home Page — Dark Mode" src="./docs/screenshots/home-dark.png" />
      <br /><sub><strong>Dark Mode</strong> (Midnight Sapphire)</sub>
    </td>
  </tr>
</table>

---

### 2. Student Dashboard (`/dashboard`)

Designed to show **only what matters to a student** — no technical clutter:

- **4 At-a-Glance Metrics:** Syllabus Progress (%), Active Subjects, Study Materials (ready count), and **Next Exam** countdown.
- **Continue Studying:** Subject cards with color-coded spines, topic completion bars, exam badges, and a one-click sparkle button to jump straight into AI Chat for that subject.
- **Recent Notes & Materials:** Clean `Ready` / `Reading…` / `Needs retry` status pills with page count and processing time.
- **Upcoming Exams & Recent Study Chats:** Stay aware of approaching exam dates and resume previous study conversations in one click.
- **Actionable Upload Banner:** Appears only when a file is actively processing or needs attention — stays completely out of the way when idle.

<p align="center">
  <img alt="ScoreOS Student Dashboard" src="./docs/screenshots/dashboard.png" width="100%" />
</p>

---

### 3. Academic Workspace & Import Syllabus (`/workspace`)

Organize your entire semester cleanly:

1. Create **Semesters** and **Subjects** (add course code, credits, max/internal/external marks, exam date, and color spine).
2. Inside any subject, manage **Overview**, **Syllabus**, **Resources**, **Topics**, **Study Chats**, and **Activity**.
3. Click any topic status icon to cycle between `Not Started → In Progress → Completed → Needs Revision`.

#### Fast Syllabus Import *(file, text, or pasted screenshot!)*

Click **Import Syllabus** inside **Workspace**, **Dashboard**, or any subject's **Syllabus** tab:

- **Drop or browse a file** (`PDF`, `DOCX`, `PPTX`, `TXT`, `MD`, `PNG`, `JPG`, `WEBP`),
- **Press `Ctrl + V`** directly with a copied screenshot or photo of your syllabus, **or**
- **Paste raw syllabus text**.

ScoreOS extracts units and topics into an **editable preview** (using your Chat LLM if configured, or a built-in **offline parser** with no API key required). Edit unit numbers, titles, weightages, or topics (one per line), then click **Save & Organize** — ScoreOS creates/updates the subject, units, and topics and automatically saves the uploaded file in your Library under `Syllabus`.

<p align="center">
  <img alt="ScoreOS Import Syllabus Modal with Ctrl+V Image Paste" src="./docs/screenshots/import-syllabus.png" width="88%" />
</p>

---

### 4. Document Library (`/library`)

Drag and drop multiple files at once — ScoreOS stores every original file safely inside `data/uploads/` and skips exact duplicates automatically.

**Supported file formats:**

| Category | Formats |
| :--- | :--- |
| Documents | `PDF`, `DOCX`, `TXT`, `MD` |
| Presentations | `PPTX` |
| Spreadsheets & Data | `XLSX`, `CSV` |
| Images & Handwritten Notes | `PNG`, `JPG`, `JPEG`, `WEBP` |

- Filter by **Subject**, **File Type**, **Status**, or search by name. Switch between **Grid** and **List** views.
- Watch **honest live page progress** during extraction — ScoreOS shows only pages that have actually finished parsing (e.g., `Parsed page 2 (2/4 done)`).
- Click any document to open the **Inspector Drawer** and browse rendered page previews, extracted text (with formatted LaTeX equations and tables), clean chunks, warnings, and **Reprocess / Retry / Download** actions.

<p align="center">
  <img alt="ScoreOS Document Library" src="./docs/screenshots/library.png" width="100%" />
</p>

---

### 5. Grounded AI Study Chat (`/chat`)

A clean, distraction-free study chat built specifically for learning from your own notes:

- **Scoped retrieval:** Choose **Entire Library**, a **Subject**, a specific **Unit**, or a **Topic** from the scope selector.
- **Adaptive Teaching Modes & Language Switcher:** Switch between `Auto`, `Concept`, `Exam-Ready`, `Numerical`, `Visual`, `Deep`, `Revision`, `Socratic`, and `Doubt` modes or flip session language (`Default`, `English`, `Hinglish`, `Hindi`) right inside the composer bar without changing your global profile.
- **Continuous Feedback Signals:** Subtle micro-chips under replies (`Helpful`, `Simpler`, `Too fast`, `Examples`, `Exam fmt`) feed the Adaptive AI Learning Agent so ScoreOS learns what output style helps you study fastest.
- **`@`-Mentions & direct uploads:** Type `@` to target specific files, subjects, units, or topics — or attach documents straight inside chat (they are processed into your Library first and tagged with persistent `Uploaded:` / `@` badges).
- **Fast / Reasoning toggle:** Use **Fast** for quick summaries or **Reasoning** for multi-step derivations and harder proofs.
- **Clean inline citations:** Answers use compact `[1]`, `[2]` badges with instant hover previews and a toggleable **Sources** panel on the right.
- **Syllabus-Gap Ask-First flow:** If you ask about a syllabus topic missing from your uploaded notes, ScoreOS pauses and asks whether you want it taught using general AI knowledge or skipped.
- **Unlimited pinning & token-smart memory:** Pin important exam chats to the top; long sessions keep the latest 4 messages verbatim while rolling older turns into a zero-token local summary so chats stay accurate without inflating input tokens; empty unused chats auto-clean after 30 minutes.
- **Save as note & Export PDF:** Save any helpful reply back to your Library as a searchable Markdown note, or export the entire formatted conversation (including vector KaTeX math, code blocks, tables, and a Sources appendix) as a print-ready **A4 PDF**.

<p align="center">
  <img alt="ScoreOS AI Study Chat" src="./docs/screenshots/ai-chat.png" width="100%" />
</p>

---

### 6. Settings, AI Routing & Local Backups (`/settings`)

Configure every part of ScoreOS without editing config files:

- **Independent task slots & fallbacks:** Assign separate providers/models (and automatic fallback backups) for **Text (Chat)**, **Vision (Images & Pages)**, and **Embeddings**.
- **Usage & Tokens History (inside AI Providers):** Track total input/output tokens (showing exact provider counts verbatim and marking fallbacks `est.`), AI call counts & average response latency, daily Recharts trends, breakdowns by feature/model/subject, and recent per-call token history — with one-click Reset.
- **Adaptive Learning (`Settings → Adaptive Learning`):** Configure your student profile, English proficiency, foundation level, preferred/secondary language, pace, teaching style, exam orientation, default chat mode, goals, and per-subject overrides. Inspect **Suggested Adaptations** (*Suggest-then-Apply* after 3+ consistent signals), expand **"What ScoreOS Knows About Me"** live prompt preview, toggle the optional background LLM gap extractor, and manage **Knowledge Gaps** (understanding gaps vs. missing notes).
- **General:** Light/Dark theme, editable base AI system prompt, and **Stop All Processes**.
- **Storage & Backups:** Real disk usage breakdown, SQLite integrity check, one-click ZIP backups (excluding encryption keys), backup deletion, and confirmed **Delete All Data**.

<p align="center">
  <img alt="ScoreOS Settings — AI Providers & Task Routing" src="./docs/screenshots/settings-providers.png" width="100%" />
</p>

---

### Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl + K` *(or `⌘ + K`)* | Open global Omni-Search across the entire OS |
| `Alt + 1` / `2` / `3` / `4` | Jump to Dashboard / Workspace / Library / AI Chat |
| `Ctrl + V` *(in Import Syllabus)* | Paste a syllabus screenshot directly from clipboard |
| `@` *(in AI Chat)* | Tag a specific document, subject, unit, or topic |
| `Esc` | Close active modal, drawer, or search overlay |

---

## ⚙️ Part 3: How ScoreOS Works (Technical)

ScoreOS separates a lightweight **React 19 + TypeScript** frontend from a modular **FastAPI** backend backed by **SQLite (WAL + FTS5)** and **Qdrant Local**. In production/one-click mode, FastAPI serves both the REST/SSE/WebSocket APIs and the compiled frontend bundle from a single process on `127.0.0.1:8000`.

### Document & RAG Pipeline

```mermaid
flowchart LR
    U["Upload / Paste\n(PDF, Office, Img, TXT)"] --> V["Validate & SHA-256\nDeduplication"]
    V --> R["Page Renderer\n(pypdfium2 / Pillow / LibreOffice*)"]
    R --> C{"Vision Model\nImage-Capable?"}
    C -- "Yes" --> VIS["Vision AI Streaming\n+ Loop Abort Guard"]
    C -- "No / Error" --> FB["Direct Text Fallback\n(PDFium / DOCX / PPTX / Tables)"]
    VIS --> SAN["Sanitizer\n(&nbsp; & Loop Cleanup)"]
    FB --> SAN
    SAN --> CH["LaTeX-Safe Semantic Chunker\n+ SHA-256 Chunk Dedup"]
    CH --> FTS["SQLite FTS5\n(Two-Tier BM25)"]
    CH --> EMB["Embeddings\n(API or Local E5-Small)"]
    EMB --> QD["Qdrant Local\n(Vector Index)"]
    Q["Student Query\n+ Scope / @-Mentions"] --> RET["Hybrid Retriever\n(RRF + Rerank + Diversity)"]
    FTS --> RET
    QD --> RET
    RET --> LLM["Streaming AI Chat\n(+ Failover & Memory)"]
    LLM --> OUT["Markdown + KaTeX\n+ Page Citations [1]"]
```

<sub><em>*LibreOffice headless is optional — if absent, DOCX/PPTX/XLSX/CSV render cleanly via Pillow with zero external system dependencies.</em></sub>

### Key Engineering Decisions

| Area | How It's Built |
| :--- | :--- |
| **Universal Vision + Auto Text Fallback** | `PDF` renders via `pypdfium2`; `DOCX`/`PPTX` use optional LibreOffice or built-in Pillow page rendering (preserving tables & embedded images); `XLSX`/`CSV` paginate into visual tables; `TXT`/`MD` extract directly as UTF-8. Before calling a Vision model, ScoreOS verifies image capability ([`capabilities.py`](./backend/app/ai/providers/capabilities.py)) and falls back automatically to embedded text extraction when unconfigured, text-only, or temporarily unavailable. |
| **Repetition-Loop Guard & Chunk Hygiene** | Vision SSE streams watch live tails for degenerate loops (e.g. repeated `&nbsp;` spam or looping lines), abort early, retry cleanly at low temperature, strip HTML artifacts via [`sanitizer.py`](./backend/app/document_processing/chunking/sanitizer.py), preserve `$$...$$` / `\begin...\end` and Markdown tables atomically in [`semantic_chunker.py`](./backend/app/document_processing/chunking/semantic_chunker.py), reject junk chunks, and deduplicate by SHA-256 fingerprint before indexing & batching embeddings (`batch_size=32`). |
| **Hybrid Local RAG** | Combines **contextualized Qdrant embeddings** (`[File \| Subject \| Section \| Page]` header prepended) with **two-tier SQLite FTS5** (`AND` query first → relaxed `OR` fallback, English + Hinglish stopwords, math symbol normalization like `∪`, `∫`, `⇒`). Results merge via **Reciprocal Rank Fusion (RRF)** with heading/phrase/term-coverage reranking, adaptive per-document diversity, and low-confidence rejection. |
| **Optional Offline Embeddings** | [`local_embedder.py`](./backend/app/rag/embeddings/local_embedder.py) runs `intfloat/multilingual-e5-small` (384-dim quantized ONNX, 100+ languages) on CPU via `fastembed` with automatic `passage:`/`query:` prefixes and a one-click SSE installer/downloader. |
| **Syllabus Import Engine** | [`syllabus_import_service.py`](./backend/app/services/syllabus_import_service.py) extracts uploaded files or pasted images/text, parses structured JSON with your Chat LLM (+ fallback provider), and drops gracefully to a deterministic regex parser when offline — always presenting an editable preview before committing to SQLite and syncing FTS5/Qdrant metadata. |
| **Rolling Chat Memory, Token Diet & Failover** | Keeps the latest 4 messages verbatim (with head/tail trimming only when history exceeds ~1,300 tokens), compacts older turns locally at zero LLM cost, deduplicates near-identical retrieved chunks, uses compact `[1] File p.3` headers, tightens system directives, and packs context within `2200` tokens. If the primary provider fails before streaming starts, ScoreOS retries transparently on your configured fallback. |
| **Adaptive AI Learning Agent (Phase 2)** | Continuously tracks English/Hinglish confusion cues, feedback chips, mode/language switches, regenerate clicks, and syllabus-gap hits locally; surfaces transparent **Suggest-then-Apply** cards after 3+ consistent signals; tracks per-subject overrides and `exam_date` urgency (`≤ 10` days); injects a compact adaptive block directly into AI Chat without separate classroom pages. |
| **PYQ Exam Coach (Phase 3)** | Reuses already-parsed Library PDFs (0× double Vision cost), supports `Ctrl+V` screenshot paste, extracts questions offline with regex (+ optional **Refine with AI**), handles internal-choice exam papers (`Solve any N`, `OR`, equal-mark pools + mandatory questions) generically, verifies papers side-by-side with scanned page previews (separate **Paper issues** & **Question issues** counts), runs a 9-engine deterministic backend (multi-topic mapping with manual lock, pure cross-paper duplicates, 3-way syllabus coverage, evolution warnings, pacing & mistake memory), works even on **1 paper**, offers an optional claim-checked **1-Minute Game Plan**, and connects every action directly to scoped AI Chat, Practice, or Library upload. |
| **Local Usage & Tokens Telemetry** | Captures exact provider `usage` JSON (via `stream_options: {"include_usage": true}` with automatic fallback retry) across Chat, Vision, Embeddings, PYQ Import, and Background Gap Extractor, honestly flagging character-based estimates (`~chars/4`). |
| **Secret Storage & Hygiene** | API keys are encrypted at rest with **Fernet** (`data/config/secret.key`, optional OS keyring), redacted from logs, never returned in plaintext to the frontend, and cleared automatically if a provider's server URL changes. Local ZIP backups exclude `secret.key` (`database/scoreos.db` inside backups holds ciphertext only). Docker binds to `127.0.0.1:8000` by default — put a reverse proxy with authentication or an SSH tunnel in front of it for any remote hosting. |
| **Accurate Progress Events** | Backend emits WebSocket `job.updated` events with monotonic parsed-page progress (`Parsed page N (done/total done)`) strictly after each page finishes parsing. |

### Repository Structure

```text
ScoreOS/
├── backend/
│   ├── alembic/                      # SQLite schema migrations (0001–0010)
│   ├── app/
│   │   ├── ai/                       # OpenAI-compatible gateway, capability checker, prompts
│   │   ├── api/v1/                   # FastAPI routers (academic, documents, search, chat, settings, modules)
│   │   ├── core/                     # Config, Fernet secrets, logging, exceptions
│   │   ├── database/                 # SQLAlchemy engine, WAL config, FTS5 helpers
│   │   ├── document_processing/      # Parsers, page renderer, Vision client, sanitizer, chunker, worker, indexer
│   │   ├── models/                   # ORM models
│   │   ├── modules/                  # Module registry (core + planned manifests)
│   │   ├── rag/                      # Embeddings (API + FastEmbed), Qdrant adapter, hybrid RRF retriever, context assembler
│   │   ├── schemas/                  # Pydantic v2 request/response contracts
│   │   └── services/                 # Business logic (academic, syllabus_import, document, chat, dashboard, search, settings)
│   ├── requirements.txt              # Core lightweight Python dependencies
│   ├── requirements-optional.txt     # Optional fastembed for offline CPU embeddings
│   └── tests/                        # Unit, integration & RAG evaluation suite (eval_rag.py)
├── frontend/
│   ├── public/brand/                 # Theme-aware logos & favicons
│   └── src/
│       ├── components/               # TopLiquidDock, OSDeskStage3D, ImportSyllabusModal, AcademicMarkdown, GlobalSearchModal, UI kit
│       ├── layouts/                  # AppShell with WebSocket live task center
│       ├── modules/                  # home, dashboard, workspace, library, chat, modules-manager, settings
│       ├── services/                 # API client, SSE streamer, WebSocket client
│       ├── stores/                   # Zustand global UI & theme state
│       └── utils/                    # Formatting & print-ready PDF chat exporter
├── docs/                             # Architecture, DB schema, API design, branding & README screenshots
├── scripts/                          # One-click setup & start scripts (Windows, macOS, Linux)
├── Dockerfile & docker-compose.yml   # Containerized single-server deployment
└── data/                             # Local user vault (gitignored — uploads, DB, Qdrant, backups, secret.key)
```

### Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 19, Vite 6, TypeScript 5.7, Tailwind CSS 4, Framer Motion, Zustand, TanStack Query, React Router 7, Lucide Icons, `react-markdown`, `remark-math` + `rehype-katex`, `rehype-highlight`, Vitest |
| **Backend** | Python 3.11–3.13, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, Alembic, HTTPX, Cryptography (Fernet), Keyring |
| **Storage & Search** | SQLite (WAL mode + FTS5 BM25), Qdrant Local, optional FastEmbed (`intfloat/multilingual-e5-small` ONNX) |
| **Document Parsing** | `pypdfium2` (PDFium), `python-docx`, `python-pptx`, `openpyxl`, Pillow, OpenCV headless, optional LibreOffice |

### Developer Mode & Automated Tests

```powershell
# Terminal 1 — Backend (avoid --reload on Windows to prevent uvicorn reload deadlocks)
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend (hot reload at http://localhost:5173; API docs at http://127.0.0.1:8000/docs)
npm --prefix frontend run dev
```

Run the test suites and RAG benchmark:

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests -v
backend\.venv\Scripts\python.exe -m pytest backend\tests\eval_rag.py -v -s
npm --prefix frontend run build
npm --prefix frontend test
```

---

## 🗺️ Roadmap (Planned Modules)

ScoreOS uses a modular registry so future phases plug directly into the existing local vault without rewriting the base application. These modules appear transparently as **Planned** inside **Modules**:

| Module | Phase | Description |
| :--- | :---: | :--- |
| **Exam Simulator** | Phase 4 | Timed mock exams built from syllabus units, PYQs, and marking schemes |
| **Answer Evaluation** | Phase 5 | Rubric-based grading for typed and handwritten answers |
| **Mistake Memory** | Phase 5 | Track conceptual errors, sign mistakes, and missing keywords with targeted drills |
| **Marks Analytics** | Phase 5 | Internal, mid-sem, practical, and end-sem tracking with SGPA/CGPA rules |
| **Marks Prediction** | Phase 5 | Confidence-bounded score estimates and what-if simulations |
| **Smart Revision** | Phase 6 | Spaced-repetition flashcards, active recall, and formula sheets |
| **Study Planner** | Phase 6 | Adaptive daily/weekly study schedules with backlog recovery |
| **Knowledge Graph** | Phase 6 | Interactive concept graph linking prerequisites, topics, notes, and PYQs |

---

## 🔒 Security & Privacy

- Binds to **`127.0.0.1`** locally by default — not exposed to the internet.
- API keys are **Fernet-encrypted at rest**, redacted from logs, and **excluded from ZIP backups**.
- All uploaded files, SQLite databases, and Qdrant indexes live in gitignored `./data/`.
- Only the top retrieved excerpts for your current question leave your machine when calling a cloud AI provider — and nothing leaves your machine if you use Ollama / LM Studio + local embeddings.
- Report vulnerabilities via [`SECURITY.md`](./SECURITY.md).

## 📚 Additional Documentation

- [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) — System design & module boundaries
- [`docs/DATABASE_SCHEMA.md`](./docs/DATABASE_SCHEMA.md) — SQLite schema & Alembic migrations
- [`docs/API_DESIGN.md`](./docs/API_DESIGN.md) — REST, SSE & WebSocket contracts
- [`docs/IMPLEMENTATION_PLAN.md`](./docs/IMPLEMENTATION_PLAN.md) — Phase 0, Phase 1 & Phase 2 execution roadmap
- [`CONTRIBUTING.md`](./CONTRIBUTING.md) — How to contribute

## License

Licensed under the [MIT License](./LICENSE).
