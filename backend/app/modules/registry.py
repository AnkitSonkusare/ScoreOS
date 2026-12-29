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
    version: str = "0.1.0"
    is_core: bool = False
    is_implemented: bool = True
    default_enabled: bool = True
    nav_entry: NavEntry | None = None
    dependencies: list[str] = Field(default_factory=list)
    routes: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)


class ModuleStatusResponse(ModuleManifest):
    enabled: bool
    status_label: str


class ModuleRegistry:
    """Central registry declaring ScoreOS core and optional toggleable modules."""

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
        # Remove obsolete module_states entries no longer registered
        for module_id, row in existing.items():
            if module_id not in self._manifests:
                db.delete(row)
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
                status_label = "Disabled"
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
                f"'{manifest.name}' is currently unavailable.",
                code="module_unavailable",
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

    reg.register(
        ModuleManifest(
            id="academic_workspace",
            name="Academic Workspace",
            description="Manage semesters, subjects, examination metadata, and editable syllabus units and topics.",
            category="core",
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
            is_core=True,
            is_implemented=True,
            default_enabled=True,
            nav_entry=NavEntry(label="Adaptive Learning", path="/settings?tab=academic", icon="Brain", group="system", order=60),
            dependencies=["local_rag_chat"],
            routes=["/settings?tab=academic"],
            capabilities=["learner_profile", "signal_tracker", "suggest_then_apply", "knowledge_gaps", "exam_urgency"],
        )
    )
    reg.register(
        ModuleManifest(
            id="pyq_intelligence",
            name="PYQ Intelligence",
            description="Extract previous-year question papers, detect repeated questions, map marks weightage, and analyze exam patterns.",
            category="intelligence",
            is_core=False,
            is_implemented=True,
            default_enabled=True,
            nav_entry=NavEntry(label="PYQ Intelligence", path="/modules/pyq-intelligence", icon="FileQuestion", group="modules", order=65),
            dependencies=["document_library", "academic_workspace"],
            routes=["/modules/pyq-intelligence"],
            capabilities=["question_extraction", "repeat_detection", "weightage_analytics", "question_bank"],
        )
    )
    return reg


module_registry = build_default_registry()
