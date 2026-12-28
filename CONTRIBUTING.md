# Contributing to ScoreOS

Thank you for helping make **ScoreOS** a fast, reliable, local-first Academic Operating System!

## Development Scope
The current open-source release is the **Base Version (Phase 0 & Phase 1)**:
- Academic Workspace (semesters, subjects, syllabus units & topics)
- Document Library & Vision AI Pipeline (all resource pages converted to images via `pypdfium2`/Pillow/optional LibreOffice and read by Vision AI)
- Local Hybrid RAG (`SQLite FTS5` + `Qdrant Local` + optional offline `multilingual-e5-small`)
- Grounded AI Study Chat (multi-provider, streaming SSE, citations, syllabus-gap ask-first, Save as Note)
- Module Manager & Local Settings

Phase 3 (**PYQ Exam Coach**) is implemented as a toggleable module under `backend/app/services/pyq/` and `frontend/src/modules/pyq/`. Future modules (Exam Simulator, Answer Evaluation, Mistake Memory, Marks Analytics, Marks Prediction, Smart Revision, Study Planner, Knowledge Graph) are tracked as roadmap slots inside the Module Manager.

## Local Setup
1. Run the setup script for your OS (`scripts/setup.ps1` on Windows or `scripts/setup.sh` on macOS/Linux).
2. Run the backend **without** `--reload` on Windows to avoid uvicorn reload deadlocks:
   ```bash
   backend/.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
   ```
3. Run the frontend dev server:
   ```bash
   npm --prefix frontend run dev
   ```

## Before Opening a Pull Request
- Keep ScoreOS lightweight for low-end PCs — put heavy optional dependencies inside `backend/requirements-optional.txt`.
- Never commit API keys, `data/`, `.env`, or local databases.
- Run all checks:
  ```bash
  backend/.venv/bin/pytest backend/tests -v
  npm --prefix frontend run build
  npm --prefix frontend test
  ```
- If you change retrieval or chunking logic, run the RAG evaluation benchmark:
  ```bash
  backend/.venv/bin/pytest backend/tests/eval_rag.py -v -s
  ```

## Code Conventions
- **Backend**: Python 3.11+, FastAPI routers stay thin (`api/v1/`), orchestration in `services/`, strict Pydantic schemas, Alembic migrations for schema changes.
- **Frontend**: React 19 + TypeScript + Tailwind v4 CSS tokens (`src/styles/tokens.css`). Avoid hardcoding arbitrary hex colors inside components.
