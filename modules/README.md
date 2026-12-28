# ScoreOS Extension Modules

This directory reserves logical boundaries for future optional ScoreOS modules (Phases 3–7).
Each module implements its backend router/service and declares a `ModuleManifest` registered
in `backend/app/modules/registry.py`.

Implemented optional modules:
- `pyq_intelligence` (Phase 3 — **PYQ Exam Coach**, implemented in `backend/app/services/pyq/` and `frontend/src/modules/pyq/`)

Reserved modules:
- `exam_simulator/` (Phase 4)
- `answer_evaluation/` (Phase 5)
- `mistake_memory/` (Phase 5)
- `marks_analytics/` (Phase 5)
- `marks_prediction/` (Phase 5)
- `smart_revision/` (Phase 6)
- `study_planner/` (Phase 6)
- `knowledge_graph/` (Phase 6)
