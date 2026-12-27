from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.exceptions import ScoreOSError
from app.models.system import ModuleState


class NavEntry(BaseModel):
    label: str
    path: str
    icon: str
    group: Literal["main", "workspace", "modules", "system"] = "modules"
    order: int = 100


class ModuleManifest(BaseModel):
    id: str
    name: str
    description: str
    category: Literal["core", "intelligence", "assessment", "analytics", "productivity"]
    phase: int
    version: str = "0.1.0"
    is_core: bool = False
    is_implemented: bool = False
    default_enabled: bool = False
    nav_entry: NavEntry | None = None
    dependencies: list[str] = Field(default_factory=list)
    routes: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)


class ModuleStatusResponse(ModuleManifest):
    enabled: bool
    status_label: str


class ModuleRegistry:
    """Central registry declaring core capabilities and future pluggable modules.

    Future modules implement their logic under ``modules/<id>/`` and register
    their manifest here (or dynamically via entry points in later releases)
    without rewriting core navigation or routing.
    """

    def __init__(self) -> None:
        self._manifests: dict[str, ModuleManifest] = {}

    def register(self, manifest: ModuleManifest) -> None:
        self._manifests[manifest.id] = manifest

    def list_manifests(self) -> list[ModuleManifest]:
        return list(self._manifests.values())

    def get(self, module_id: str) -> ModuleManifest | None:
        return self._manifests.get(module_id)

    def seed_defaults(self, db: Session) -> None:
        existing = {row.module_id: row for row in db.query(ModuleState).all()}
        changed = False
        for manifest in self._manifests.values():
            if manifest.id not in existing:
                db.add(
                    ModuleState(
                        module_id=manifest.id,
                        enabled=True if manifest.is_core else manifest.default_enabled,
                    )
                )
                changed = True
        if changed:
            db.commit()

    def get_all_with_state(self, db: Session) -> list[ModuleStatusResponse]:
        states = {row.module_id: row.enabled for row in db.query(ModuleState).all()}
        results: list[ModuleStatusResponse] = []
        for m in self._manifests.values():
            enabled = True if m.is_core else (states.get(m.id, m.default_enabled) and m.is_implemented)
            if m.is_core:
                status_label = "Core · Active"
            elif m.is_implemented:
                status_label = "Active" if enabled else "Disabled"
            else:
                status_label = f"Planned · Phase {m.phase}"
            results.append(
                ModuleStatusResponse(**m.model_dump(), enabled=enabled, status_label=status_label)
            )
        return results

    def set_enabled(self, db: Session, module_id: str, enabled: bool) -> ModuleStatusResponse:
        manifest = self.get(module_id)
        if manifest is None:
            raise ScoreOSError(f"Unknown module '{module_id}'", code="module_not_found", status_code=404)
        if manifest.is_core and not enabled:
            raise ScoreOSError(
                f"Core module '{manifest.name}' is required and cannot be disabled.",
                code="core_module_locked",
                status_code=400,
            )
        if not manifest.is_implemented and enabled:
            raise ScoreOSError(
                f"'{manifest.name}' is planned for Phase {manifest.phase} and is not yet implemented.",
                code="module_not_implemented",
                status_code=400,
            )
        row = db.query(ModuleState).filter(ModuleState.module_id == module_id).first()
        if row is None:
            row = ModuleState(module_id=module_id, enabled=enabled)
            db.add(row)
        else:
            row.enabled = enabled
        db.commit()
        status_label = "Core · Active" if manifest.is_core else ("Active" if enabled else "Disabled")
        return ModuleStatusResponse(**manifest.model_dump(), enabled=enabled, status_label=status_label)


def build_default_registry() -> ModuleRegistry:
    reg = ModuleRegistry()

    # Core System (Phase 0 & Phase 1)
    reg.register(
        ModuleManifest(
            id="academic_workspace",
            name="Academic Workspace",
            description="Manage semesters, subjects, examination metadata, and editable syllabus units and topics.",
            category="core",
            phase=1,
            is_core=True,
            is_implemented=True,
            default_enabled=True,
            nav_entry=NavEntry(label="My Workspace", path="/workspace", icon="BookOpen", group="main", order=20),
            routes=["/workspace", "/workspace/:subjectId"],
            capabilities=["semesters", "subjects", "syllabus_tree", "topic_status"],
        )
    )
    reg.register(
        ModuleManifest(
            id="document_library",
            name="Document Library & Engine",
            description="Local document vault with Vision-first extraction, automatic text fallback, chunking, and processing queue.",
            category="core",
            phase=1,
            is_core=True,
            is_implemented=True,
            default_enabled=True,
            nav_entry=NavEntry(label="Library", path="/library", icon="FolderKanban", group="main", order=30),
            routes=["/library"],
            capabilities=["upload", "deduplication", "extraction", "chunking", "fts5_index", "qdrant_index"],
        )
    )
    reg.register(
        ModuleManifest(
            id="local_rag_chat",
            name="Academic AI Chat & RAG",
            description="Source-grounded study conversations backed by hybrid FTS5 + Qdrant retrieval and OpenAI-compatible providers.",
            category="core",
            phase=1,
            is_core=True,
            is_implemented=True,
            default_enabled=True,
            nav_entry=NavEntry(label="AI Chat", path="/chat", icon="MessageSquareText", group="main", order=50),
            dependencies=["document_library"],
            routes=["/chat", "/chat/:conversationId"],
            capabilities=["hybrid_rag", "streaming", "citations", "attachments", "multi_provider"],
        )
    )
    reg.register(
        ModuleManifest(
            id="adaptive_learning_agent",
            name="Adaptive AI Learning Agent",
            description="Personalizes AI Chat using student profile, pace, language, exam strategy, continuous signals, Suggest-then-Apply adaptations, and knowledge gaps.",
            category="intelligence",
            phase=2,
            is_core=True,
            is_implemented=True,
            default_enabled=True,
            nav_entry=NavEntry(label="Adaptive Learning", path="/settings?tab=academic", icon="Brain", group="system", order=60),
            dependencies=["local_rag_chat"],
            routes=["/settings?tab=academic"],
            capabilities=["learner_profile", "signal_tracker", "suggest_then_apply", "knowledge_gaps", "exam_urgency"],
        )
    )

    # Planned Optional Modules (PRD Section 4.2 & Section 13 of prompt)
    planned_modules = [
        ModuleManifest(
            id="pyq_intelligence",
            name="PYQ Intelligence",
            description="Extract previous-year question papers, detect repeated questions, map marks weightage, and analyze exam patterns.",
            category="intelligence",
            phase=3,
            dependencies=["document_library", "academic_workspace"],
            routes=["/modules/pyq-intelligence"],
            capabilities=["question_extraction", "repeat_detection", "weightage_analytics", "question_bank"],
        ),
        ModuleManifest(
            id="exam_simulator",
            name="Exam Simulator",
            description="Realistic timed mock examinations generated from syllabus units, PYQs, and custom marking schemes.",
            category="assessment",
            phase=4,
            dependencies=["academic_workspace", "pyq_intelligence"],
            routes=["/modules/exam-simulator"],
            capabilities=["timed_tests", "question_palette", "auto_submit", "section_rules"],
        ),
        ModuleManifest(
            id="answer_evaluation",
            name="Answer Evaluation",
            description="Rubric-driven evaluation for typed and handwritten answers with marks breakdown and override history.",
            category="assessment",
            phase=5,
            dependencies=["local_rag_chat", "document_library"],
            routes=["/modules/answer-evaluation"],
            capabilities=["rubric_grading", "point_coverage", "handwritten_eval", "human_override"],
        ),
        ModuleManifest(
            id="mistake_memory",
            name="Mistake Memory",
            description="Persistent log of conceptual errors, sign mistakes, and missing keywords tied to targeted follow-up practice.",
            category="intelligence",
            phase=5,
            dependencies=["answer_evaluation", "exam_simulator"],
            routes=["/modules/mistake-memory"],
            capabilities=["error_taxonomy", "recurrence_tracking", "targeted_drills"],
        ),
        ModuleManifest(
            id="marks_analytics",
            name="Marks Analytics",
            description="Track internal, mid-semester, practical, and end-semester scores with institution-specific SGPA/CGPA rules.",
            category="analytics",
            phase=5,
            dependencies=["academic_workspace"],
            routes=["/modules/marks-analytics"],
            capabilities=["score_tracking", "subject_trends", "custom_grading_rules"],
        ),
        ModuleManifest(
            id="marks_prediction",
            name="Marks Prediction",
            description="Confidence-bounded score range estimates and what-if simulations grounded in mastery and historical scores.",
            category="analytics",
            phase=5,
            dependencies=["marks_analytics", "pyq_intelligence"],
            routes=["/modules/marks-prediction"],
            capabilities=["score_ranges", "what_if_analysis", "opportunity_ranking"],
        ),
        ModuleManifest(
            id="smart_revision",
            name="Smart Revision",
            description="Spaced-repetition scheduling, active recall prompts, flashcards, and quick revision sheets prioritized by exam proximity.",
            category="intelligence",
            phase=6,
            dependencies=["academic_workspace", "local_rag_chat"],
            routes=["/modules/smart-revision"],
            capabilities=["spaced_repetition", "flashcards", "formula_recall", "weak_topic_queue"],
        ),
        ModuleManifest(
            id="study_planner",
            name="Study Planner",
            description="Adaptive daily and weekly study plans that automatically reschedule missed sessions around exam dates.",
            category="productivity",
            phase=6,
            dependencies=["academic_workspace"],
            routes=["/modules/study-planner"],
            capabilities=["adaptive_schedule", "backlog_recovery", "session_tracking"],
        ),
        ModuleManifest(
            id="knowledge_graph",
            name="Knowledge Graph",
            description="Interactive concept map connecting prerequisites, topics, formulas, documents, and PYQs across subjects.",
            category="intelligence",
            phase=6,
            dependencies=["academic_workspace", "document_library"],
            routes=["/modules/knowledge-graph"],
            capabilities=["prerequisite_links", "cross_subject_graph", "gap_detection"],
        ),
        ModuleManifest(
            id="pdf_studio",
            name="PDF Studio",
            description="Structured long-form PDF production engine for notes, formula books, mock papers, and validated revision guides.",
            category="productivity",
            phase=7,
            dependencies=["document_library", "local_rag_chat"],
            routes=["/modules/pdf-studio"],
            capabilities=["chapter_pipeline", "latex_rendering", "layout_validation", "cover_themes"],
        ),
    ]
    for mod in planned_modules:
        reg.register(mod)
    return reg


module_registry = build_default_registry()
