import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Brain,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Eye,
  MessageSquare,
  Plus,
  RotateCcw,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { ConfirmDialog, Modal } from "@/components/ui/Overlay";
import { Badge, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type {
  AdaptationSuggestionItem,
  AdaptiveOverview,
  KnowledgeGapItem,
  LearnerProfile,
  Subject,
  SubjectLearningProfile,
  TeachingMode,
} from "@/types/api";
import { formatRelativeDate } from "@/utils/format";

const LANG_PRESETS = ["English", "Hinglish", "Hindi"];

const TEACHING_MODES: { value: TeachingMode; label: string }[] = [
  { value: "auto", label: "Auto (adaptive)" },
  { value: "concept", label: "Concept" },
  { value: "exam", label: "Exam-Ready" },
  { value: "numerical", label: "Numerical" },
  { value: "visual", label: "Visual & Tables" },
  { value: "deep", label: "Deep Understanding" },
  { value: "revision", label: "Quick Revision" },
  { value: "socratic", label: "Socratic" },
  { value: "doubt", label: "Doubt Solver" },
];

const FIELD_LABELS: Record<string, string> = {
  preferred_language: "Language",
  explanation_complexity: "Complexity",
  learning_pace: "Learning Pace",
  teaching_style: "Teaching Style",
  exam_orientation: "Exam Orientation",
  default_teaching_mode: "Default Mode",
};

const SOURCE_LABELS: Record<string, string> = {
  chat_confusion: "Chat cue",
  feedback: "Reply feedback",
  quiz_miss: "Quick check",
  syllabus_gap: "Missing notes",
  llm_extractor: "AI extractor",
  manual: "Added manually",
};

export function AdaptiveLearningTab() {
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);

  const [previewSubjectId, setPreviewSubjectId] = useState<string>("");
  const [promptOpen, setPromptOpen] = useState(false);

  const [gapStatus, setGapStatus] = useState<"all" | "open" | "resolved" | "dismissed">("open");
  const [gapType, setGapType] = useState<"all" | "understanding" | "notes_missing">("all");
  const [gapSubject, setGapSubject] = useState<string>("");

  const [addGapOpen, setAddGapOpen] = useState(false);
  const [newGap, setNewGap] = useState({
    concept: "",
    subject_id: "",
    gap_type: "understanding" as "understanding" | "notes_missing",
    severity: "medium" as "low" | "medium" | "high",
    description: "",
  });

  const [editingSubject, setEditingSubject] = useState<Subject | null>(null);
  const [subjForm, setSubjForm] = useState({
    preferred_language: "",
    explanation_complexity: "",
    learning_pace: "",
    teaching_style: "",
    exam_orientation: "",
    default_teaching_mode: "",
    notes: "",
  });

  const [resetOpen, setResetOpen] = useState(false);
  const [includeManualOnReset, setIncludeManualOnReset] = useState(false);

  const { data: subjects = [] } = useQuery({
    queryKey: ["subjects"],
    queryFn: () => api.get<Subject[]>("/subjects"),
  });

  const { data: overview, isLoading } = useQuery({
    queryKey: ["adaptive-overview", previewSubjectId],
    queryFn: () =>
      api.get<AdaptiveOverview>(
        `/adaptive/overview${previewSubjectId ? `?subject_id=${encodeURIComponent(previewSubjectId)}` : ""}`
      ),
  });

  const { data: gaps = [] } = useQuery({
    queryKey: ["adaptive-gaps", gapStatus, gapType, gapSubject],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (gapStatus !== "all") qs.set("status", gapStatus);
      if (gapType !== "all") qs.set("gap_type", gapType);
      if (gapSubject) qs.set("subject_id", gapSubject);
      return api.get<KnowledgeGapItem[]>(`/adaptive/gaps?${qs.toString()}`);
    },
  });

  const [draft, setDraft] = useState<LearnerProfile | null>(null);
  useEffect(() => {
    if (overview?.profile) setDraft(overview.profile);
  }, [overview?.profile]);

  const invalidateAll = () => {
    queryClient.invalidateQueries({ queryKey: ["adaptive-overview"] });
    queryClient.invalidateQueries({ queryKey: ["adaptive-gaps"] });
    queryClient.invalidateQueries({ queryKey: ["settings"] });
    queryClient.invalidateQueries({ queryKey: ["conversation"] });
  };

  const saveProfileMut = useMutation({
    mutationFn: (payload: Partial<LearnerProfile>) =>
      api.patch<LearnerProfile>("/adaptive/profile", payload),
    onSuccess: () => {
      invalidateAll();
      pushToast({ title: "Adaptive profile saved", variant: "success" });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not save profile", description: err.message, variant: "error" });
    },
  });

  const applySugMut = useMutation({
    mutationFn: (id: string) =>
      api.post<AdaptationSuggestionItem>(`/adaptive/suggestions/${id}/apply`),
    onSuccess: (s) => {
      invalidateAll();
      pushToast({
        title: "Suggestion applied",
        description: `${FIELD_LABELS[s.target_field] || s.target_field} updated to "${s.suggested_value}".`,
        variant: "success",
      });
    },
  });

  const dismissSugMut = useMutation({
    mutationFn: (id: string) =>
      api.post<AdaptationSuggestionItem>(`/adaptive/suggestions/${id}/dismiss`),
    onSuccess: () => {
      invalidateAll();
      pushToast({ title: "Suggestion dismissed", variant: "info" });
    },
  });

  const upsertSubjMut = useMutation({
    mutationFn: () => {
      if (!editingSubject) return Promise.resolve();
      return api.put(`/adaptive/subjects/${editingSubject.id}`, {
        preferred_language: subjForm.preferred_language.trim() || null,
        explanation_complexity: subjForm.explanation_complexity || null,
        learning_pace: subjForm.learning_pace || null,
        teaching_style: subjForm.teaching_style || null,
        exam_orientation: subjForm.exam_orientation || null,
        default_teaching_mode: subjForm.default_teaching_mode || null,
        notes: subjForm.notes.trim() || null,
      });
    },
    onSuccess: () => {
      setEditingSubject(null);
      invalidateAll();
      pushToast({ title: "Subject strategy saved", variant: "success" });
    },
  });

  const removeSubjMut = useMutation({
    mutationFn: (subjectId: string) => api.delete(`/adaptive/subjects/${subjectId}`),
    onSuccess: () => {
      invalidateAll();
      pushToast({ title: "Subject override removed", variant: "info" });
    },
  });

  const createGapMut = useMutation({
    mutationFn: () =>
      api.post("/adaptive/gaps", {
        concept: newGap.concept.trim(),
        subject_id: newGap.subject_id || null,
        gap_type: newGap.gap_type,
        severity: newGap.severity,
        description: newGap.description.trim() || null,
      }),
    onSuccess: () => {
      setAddGapOpen(false);
      setNewGap({ concept: "", subject_id: "", gap_type: "understanding", severity: "medium", description: "" });
      invalidateAll();
      pushToast({ title: "Knowledge gap added", variant: "success" });
    },
  });

  const updateGapMut = useMutation({
    mutationFn: ({ id, status }: { id: string; status: KnowledgeGapItem["status"] }) =>
      api.patch(`/adaptive/gaps/${id}`, { status }),
    onSuccess: () => invalidateAll(),
  });

  const deleteGapMut = useMutation({
    mutationFn: (id: string) => api.delete(`/adaptive/gaps/${id}`),
    onSuccess: () => {
      invalidateAll();
      pushToast({ title: "Gap deleted", variant: "info" });
    },
  });

  const resetMut = useMutation({
    mutationFn: () =>
      api.post<{ signals_deleted: number; suggestions_deleted: number; gaps_deleted: number }>(
        "/adaptive/reset",
        { include_manual_gaps: includeManualOnReset }
      ),
    onSuccess: (res) => {
      setResetOpen(false);
      invalidateAll();
      pushToast({
        title: "Learned patterns reset",
        description: `Cleared ${res.signals_deleted} signals, ${res.suggestions_deleted} suggestions, ${res.gaps_deleted} gaps.`,
        variant: "success",
      });
    },
  });

  if (isLoading || !overview || !draft) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-28 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const spBySubject = new Map<string, SubjectLearningProfile>(
    overview.subject_profiles.map((p) => [p.subject_id, p])
  );

  const openSubjectEditor = (s: Subject) => {
    const existing = spBySubject.get(s.id);
    setSubjForm({
      preferred_language: existing?.preferred_language || "",
      explanation_complexity: existing?.explanation_complexity || "",
      learning_pace: existing?.learning_pace || "",
      teaching_style: existing?.teaching_style || "",
      exam_orientation: existing?.exam_orientation || "",
      default_teaching_mode: existing?.default_teaching_mode || "",
      notes: existing?.notes || "",
    });
    setEditingSubject(s);
  };

  return (
    <div className="space-y-5">
      {/* 1. Suggest-then-Apply Cards (Better #1) */}
      {overview.pending_suggestions.length > 0 && (
        <div className="rounded-[var(--radius-md)] border border-[var(--accent-primary)]/35 bg-[var(--accent-primary-soft)]/40 p-4 space-y-3">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-[var(--accent-primary)]" />
            <h3 className="text-[13.5px] font-semibold text-[var(--text-primary)]">
              Suggested Adaptations ({overview.pending_suggestions.length})
            </h3>
            <span className="text-[11.5px] text-[var(--text-secondary)]">
              Based on your real AI Chat signals — nothing changes until you approve.
            </span>
          </div>
          <div className="space-y-2">
            {overview.pending_suggestions.map((s) => (
              <div
                key={s.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-[var(--border-default)] bg-[var(--surface-panel)] px-3.5 py-2.5"
              >
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                    <Badge tone="accent">{s.subject_name || "Global"}</Badge>
                    <span className="font-mono text-[var(--text-tertiary)]">
                      {FIELD_LABELS[s.target_field] || s.target_field}: {s.current_value || "default"} →{" "}
                      <strong className="text-[var(--text-primary)]">{s.suggested_value}</strong>
                    </span>
                    <span className="text-[var(--text-tertiary)]">· {s.evidence_count} signals</span>
                  </div>
                  <p className="text-[12.5px] text-[var(--text-primary)]">{s.reason}</p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={applySugMut.isPending}
                    onClick={() => applySugMut.mutate(s.id)}
                  >
                    <Check className="h-3.5 w-3.5" /> Apply
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={dismissSugMut.isPending}
                    onClick={() => dismissSugMut.mutate(s.id)}
                  >
                    <X className="h-3.5 w-3.5" /> Dismiss
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 2. Student Profile, Language, Pace & Exam Strategy */}
      <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-[14.5px] font-semibold">Student Profile &amp; Teaching Defaults</h3>
            <p className="text-[12px] text-[var(--text-secondary)]">
              Language preference never lowers technical depth — ScoreOS teaches purely inside AI Chat using these settings.
            </p>
          </div>
          {overview.active_exam_hint && (
            <Badge tone="warning">{overview.active_exam_hint}</Badge>
          )}
        </div>

        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <div>
            <Label>Display Name</Label>
            <Input
              value={draft.display_name}
              onChange={(e) => setDraft({ ...draft, display_name: e.target.value })}
            />
          </div>

          <div className="sm:col-span-2 lg:col-span-2">
            <Label>Preferred Language</Label>
            <div className="flex flex-wrap items-center gap-2">
              {LANG_PRESETS.map((lang) => (
                <button
                  key={lang}
                  type="button"
                  onClick={() => setDraft({ ...draft, preferred_language: lang })}
                  className={`h-9 rounded-[var(--radius-xs)] border px-3 text-[12px] font-medium cursor-pointer transition-colors ${
                    draft.preferred_language.toLowerCase() === lang.toLowerCase()
                      ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
                      : "border-[var(--border-default)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:bg-[var(--surface-hover)]"
                  }`}
                >
                  {lang}
                </button>
              ))}
              <Input
                className="flex-1 min-w-[140px]"
                value={draft.preferred_language}
                onChange={(e) => setDraft({ ...draft, preferred_language: e.target.value })}
                placeholder="Custom language…"
              />
            </div>
          </div>

          <div>
            <Label>Secondary Language (optional)</Label>
            <Input
              value={draft.secondary_language || ""}
              onChange={(e) => setDraft({ ...draft, secondary_language: e.target.value || null })}
              placeholder="e.g. English for technical terms"
            />
          </div>

          <div>
            <Label>English Proficiency</Label>
            <Select
              value={draft.english_proficiency || "comfortable"}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  english_proficiency: e.target.value as LearnerProfile["english_proficiency"],
                })
              }
            >
              <option value="basic">Basic (keep English wording simple)</option>
              <option value="comfortable">Comfortable (standard)</option>
              <option value="fluent">Fluent (academic vocabulary)</option>
            </Select>
          </div>

          <div>
            <Label>Existing Subject Foundation</Label>
            <Select
              value={draft.existing_knowledge_level || "mixed"}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  existing_knowledge_level: e.target.value as LearnerProfile["existing_knowledge_level"],
                })
              }
            >
              <option value="new_to_subject">New to topics (define basics)</option>
              <option value="mixed">Mixed background</option>
              <option value="strong">Strong foundation (skip basics)</option>
            </Select>
          </div>

          <div>
            <Label>Explanation Complexity</Label>
            <Select
              value={draft.explanation_complexity}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  explanation_complexity: e.target.value as LearnerProfile["explanation_complexity"],
                })
              }
            >
              <option value="beginner">Beginner (first principles)</option>
              <option value="intermediate">Intermediate (university standard)</option>
              <option value="advanced">Advanced (rigorous &amp; formal)</option>
              <option value="exam_focused">Exam-Focused (marks-oriented)</option>
            </Select>
          </div>

          <div>
            <Label>Learning Pace</Label>
            <Select
              value={draft.learning_pace}
              onChange={(e) =>
                setDraft({ ...draft, learning_pace: e.target.value as LearnerProfile["learning_pace"] })
              }
            >
              <option value="slow">Slow &amp; thorough</option>
              <option value="balanced">Balanced</option>
              <option value="fast">Fast &amp; crisp</option>
            </Select>
          </div>

          <div>
            <Label>Teaching Style</Label>
            <Select
              value={draft.teaching_style}
              onChange={(e) =>
                setDraft({ ...draft, teaching_style: e.target.value as LearnerProfile["teaching_style"] })
              }
            >
              <option value="step_by_step">Step by step</option>
              <option value="examples_first">Examples first</option>
              <option value="concise">Concise bullet summary</option>
              <option value="detailed">Detailed derivations</option>
              <option value="socratic">Socratic questioning</option>
            </Select>
          </div>

          <div>
            <Label>Exam Orientation</Label>
            <Select
              value={draft.exam_orientation}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  exam_orientation: e.target.value as LearnerProfile["exam_orientation"],
                })
              }
            >
              <option value="conceptual">Conceptual (deep mastery)</option>
              <option value="balanced">Balanced</option>
              <option value="marks_focused">Marks-Focused (2/5/10-mark framing)</option>
            </Select>
          </div>

          <div>
            <Label>Default Chat Teaching Mode</Label>
            <Select
              value={draft.default_teaching_mode || "auto"}
              onChange={(e) =>
                setDraft({ ...draft, default_teaching_mode: e.target.value as TeachingMode })
              }
            >
              {TEACHING_MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </Select>
          </div>

          <div>
            <Label>Target Marks (%)</Label>
            <Input
              type="number"
              min={0}
              max={100}
              value={draft.global_target_marks ?? ""}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  global_target_marks: e.target.value === "" ? null : Number(e.target.value),
                })
              }
              placeholder="e.g. 85"
            />
          </div>

          <div className="sm:col-span-2 lg:col-span-2">
            <Label>Academic Goals</Label>
            <Textarea
              rows={2}
              value={draft.academic_goals || ""}
              onChange={(e) => setDraft({ ...draft, academic_goals: e.target.value || null })}
              placeholder="e.g. Score 85%+ in End Sem exams, build clear intuition for key concepts and problem-solving…"
            />
          </div>

          <div>
            <Label>Interests / Analogies Domain</Label>
            <Textarea
              rows={2}
              value={draft.subject_interests || ""}
              onChange={(e) => setDraft({ ...draft, subject_interests: e.target.value || null })}
              placeholder="e.g. everyday life, sports, real-world examples"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-[var(--border-subtle)]">
          <div className="flex flex-wrap gap-4 text-[12px] text-[var(--text-primary)]">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={draft.adaptive_enabled ?? true}
                onChange={(e) => setDraft({ ...draft, adaptive_enabled: e.target.checked })}
              />
              Continuous signal tracking
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={draft.auto_exam_urgency ?? true}
                onChange={(e) => setDraft({ ...draft, auto_exam_urgency: e.target.checked })}
              />
              Auto-adjust near exam date (&lt; 10d)
            </label>
            <label
              className="flex items-center gap-2 cursor-pointer"
              title="Runs silently after AI replies finish to extract concept gaps using a tiny LLM call."
            >
              <input
                type="checkbox"
                checked={draft.llm_gap_extractor_enabled ?? false}
                onChange={(e) =>
                  setDraft({ ...draft, llm_gap_extractor_enabled: e.target.checked })
                }
              />
              Post-reply LLM gap extractor <Badge tone="neutral">Optional</Badge>
            </label>
          </div>
          <Button
            variant="primary"
            size="sm"
            disabled={saveProfileMut.isPending}
            onClick={() => saveProfileMut.mutate(draft)}
          >
            {saveProfileMut.isPending ? "Saving…" : "Save Profile"}
          </Button>
        </div>
      </div>

      {/* 3. Continuous Signal Tracker & Observed Patterns + Prompt Preview (Better #2) */}
      <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]">
              <Activity className="h-4 w-4" />
            </span>
            <div>
              <h3 className="text-[14px] font-semibold">Continuous Signal Tracker (Last 30 Days)</h3>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Captures feedback chips, confusion cues, mode/language switches, and quick-check scores locally — zero extra latency.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Badge tone="accent">{overview.total_signals_30d} signals</Badge>
            <Button variant="ghost" size="sm" onClick={() => setResetOpen(true)}>
              <RotateCcw className="h-3.5 w-3.5" /> Reset Learned Data
            </Button>
          </div>
        </div>

        {overview.observed_insights.length > 0 ? (
          <div className="grid sm:grid-cols-3 gap-3">
            {overview.observed_insights.map((ins) => (
              <div
                key={ins.dimension}
                className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-1.5"
              >
                <p className="font-mono text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">
                  {ins.dimension}
                </p>
                <p className="text-[13px] font-semibold text-[var(--text-primary)] truncate">
                  {ins.top_signal}
                </p>
                <div className="h-1.5 w-full rounded-full bg-[var(--surface-hover)] overflow-hidden">
                  <div
                    className="h-full rounded-full bg-[var(--accent-primary)]"
                    style={{ width: `${ins.score_pct}%` }}
                  />
                </div>
                <p className="text-[11px] text-[var(--text-tertiary)]">
                  {ins.score_pct}% weight · {ins.evidence_count} evidence points
                </p>
              </div>
            ))}
          </div>
        ) : (
          <p className="rounded-[12px] border border-dashed border-[var(--border-default)] px-4 py-3 text-[12px] text-[var(--text-secondary)]">
            No learning signals yet. Click feedback chips (<em>Helpful, Simpler, More examples, Exam answer</em>) or chat normally — ScoreOS will surface evidence-based suggestions here once 3+ consistent signals appear.
          </p>
        )}

        {overview.signal_counts.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {overview.signal_counts.map((sc) => (
              <span
                key={sc.signal_type}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-subtle)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)]"
              >
                <span>{sc.label}</span>
                <span className="font-mono font-semibold text-[var(--text-primary)]">{sc.count}</span>
              </span>
            ))}
          </div>
        )}

        {/* Collapsible Live Prompt Preview ("What ScoreOS Knows About Me") */}
        <div className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
            <button
              type="button"
              onClick={() => setPromptOpen((o) => !o)}
              className="flex items-center gap-2 text-[12.5px] font-semibold text-[var(--text-primary)] cursor-pointer"
            >
              {promptOpen ? (
                <ChevronDown className="h-4 w-4 text-[var(--text-tertiary)]" />
              ) : (
                <ChevronRight className="h-4 w-4 text-[var(--text-tertiary)]" />
              )}
              <Eye className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
              What ScoreOS Knows About Me (Prompt Preview)
            </button>
            <div className="flex items-center gap-2">
              <Badge tone="neutral">~{overview.prompt_token_estimate} tokens</Badge>
              {subjects.length > 0 && (
                <Select
                  aria-label="Preview subject"
                  value={previewSubjectId}
                  onChange={(e) => setPreviewSubjectId(e.target.value)}
                  className="h-7 w-[170px] text-[11.5px]"
                >
                  <option value="">Global defaults</option>
                  {subjects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </Select>
              )}
            </div>
          </div>
          {promptOpen && (
            <pre className="border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5 text-[11.5px] leading-relaxed font-mono text-[var(--text-secondary)] whitespace-pre-wrap overflow-x-auto">
              {overview.prompt_preview}
            </pre>
          )}
        </div>
      </div>

      {/* 4. Per-Subject Strategy Overrides */}
      <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-3">
        <div>
          <h3 className="text-[14px] font-semibold">Per-Subject Strategy Overrides</h3>
          <p className="text-[12px] text-[var(--text-secondary)]">
            Use different teaching styles for different subjects (e.g. Step-by-step for quantitative courses, Visual + Analogies for theory courses).
          </p>
        </div>
        {subjects.length === 0 ? (
          <p className="text-[12px] text-[var(--text-tertiary)]">
            Create a subject in <Link to="/workspace" className="text-[var(--accent-primary)] hover:underline">Workspace</Link> to customize per-subject overrides.
          </p>
        ) : (
          <div className="divide-y divide-[var(--border-subtle)]">
            {subjects.map((s) => {
              const ov = spBySubject.get(s.id);
              const chips = [
                ov?.preferred_language,
                ov?.learning_pace && `${ov.learning_pace} pace`,
                ov?.teaching_style && ov.teaching_style.replace("_", " "),
                ov?.default_teaching_mode && `${ov.default_teaching_mode} mode`,
                ov?.exam_orientation && ov.exam_orientation.replace("_", " "),
              ].filter(Boolean);
              return (
                <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-[12.5px]">
                  <div className="min-w-0">
                    <p className="font-medium text-[var(--text-primary)]">{s.name}</p>
                    <p className="text-[11.5px] text-[var(--text-tertiary)]">
                      {chips.length > 0 ? chips.join(" · ") : "Inherits global adaptive profile"}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button variant="secondary" size="sm" onClick={() => openSubjectEditor(s)}>
                      {ov ? "Edit override" : "Customize"}
                    </Button>
                    {ov && (
                      <Button
                        variant="ghost"
                        size="sm"
                        title="Reset to global defaults"
                        onClick={() => removeSubjMut.mutate(s.id)}
                      >
                        <Trash2 className="h-3.5 w-3.5 text-[var(--text-tertiary)]" />
                      </Button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 5. Knowledge Gaps Manager */}
      <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-4">
        <div className="flex flex-wrap sm:flex-nowrap items-start justify-between gap-3">
          <div className="flex items-start gap-2.5 min-w-0 flex-1">
            <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] bg-[var(--status-warning-soft)] text-[var(--status-warning)]">
              <Brain className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <h3 className="text-[14px] font-semibold">Knowledge Gaps</h3>
              <p className="text-[12px] text-[var(--text-secondary)]">
                <strong>{overview.open_gaps_count}</strong> understanding gap(s) ·{" "}
                <strong>{overview.notes_gaps_count}</strong> missing-notes topic(s) ·{" "}
                <strong>{overview.resolved_gaps_count}</strong> resolved. Top 3 open understanding gaps guide AI Chat automatically.
              </p>
            </div>
          </div>
          <Button variant="primary" size="sm" className="shrink-0" onClick={() => setAddGapOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> Add Weak Topic
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="Filter gap status"
            value={gapStatus}
            onChange={(e) => setGapStatus(e.target.value as typeof gapStatus)}
            className="h-8 w-[140px]"
          >
            <option value="open">Open</option>
            <option value="resolved">Resolved</option>
            <option value="dismissed">Dismissed</option>
            <option value="all">All statuses</option>
          </Select>
          <Select
            aria-label="Filter gap type"
            value={gapType}
            onChange={(e) => setGapType(e.target.value as typeof gapType)}
            className="h-8 w-[165px]"
          >
            <option value="all">All types</option>
            <option value="understanding">Understanding gaps</option>
            <option value="notes_missing">Missing notes</option>
          </Select>
          {subjects.length > 0 && (
            <Select
              aria-label="Filter gap subject"
              value={gapSubject}
              onChange={(e) => setGapSubject(e.target.value)}
              className="h-8 w-[190px]"
            >
              <option value="">All subjects</option>
              {subjects.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          )}
        </div>

        {gaps.length === 0 ? (
          <p className="rounded-[12px] border border-dashed border-[var(--border-default)] px-4 py-4 text-center text-[12px] text-[var(--text-tertiary)]">
            No knowledge gaps matching this filter. ScoreOS detects them automatically from chat confusion cues, reply feedback, quick checks, and syllabus misses.
          </p>
        ) : (
          <div className="divide-y divide-[var(--border-subtle)]">
            {gaps.map((g) => (
              <div key={g.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[13px] font-semibold text-[var(--text-primary)]">
                      <AcademicMarkdown inline content={g.concept} />
                    </span>
                    <Badge tone={g.gap_type === "understanding" ? "warning" : "neutral"}>
                      {g.gap_type === "understanding" ? "Understanding" : "Missing notes"}
                    </Badge>
                    <Badge
                      tone={g.severity === "high" ? "error" : g.severity === "medium" ? "warning" : "neutral"}
                    >
                      {g.severity} · ×{g.hit_count}
                    </Badge>
                    {g.subject_name && <Badge tone="accent">{g.subject_name}</Badge>}
                  </div>
                  <p className="text-[11.5px] text-[var(--text-tertiary)]">
                    {SOURCE_LABELS[g.source] || g.source} · Last seen {formatRelativeDate(g.last_seen_at)}
                    {g.description ? (
                      <>
                        {" — "}
                        <AcademicMarkdown inline content={g.description} />
                      </>
                    ) : null}
                  </p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <Link
                    to={g.subject_id ? `/chat?subject=${g.subject_id}` : "/chat"}
                    className="inline-flex h-7 items-center gap-1 rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-2.5 text-[11.5px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)]"
                  >
                    <MessageSquare className="h-3 w-3" /> Study
                  </Link>
                  {g.status !== "resolved" ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => updateGapMut.mutate({ id: g.id, status: "resolved" })}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5 text-[var(--status-success)]" /> Resolve
                    </Button>
                  ) : (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => updateGapMut.mutate({ id: g.id, status: "open" })}
                    >
                      Reopen
                    </Button>
                  )}
                  {g.status !== "dismissed" && g.status !== "resolved" && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => updateGapMut.mutate({ id: g.id, status: "dismissed" })}
                    >
                      Dismiss
                    </Button>
                  )}
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`Delete gap ${g.concept}`}
                    onClick={() => deleteGapMut.mutate(g.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5 text-[var(--text-tertiary)]" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Add Manual Weak Topic Modal */}
      <Modal
        open={addGapOpen}
        onClose={() => setAddGapOpen(false)}
        title="Add Weak Topic / Knowledge Gap"
        description="ScoreOS will gently reinforce this concept when relevant inside AI Chat."
        footer={
          <>
            <Button variant="ghost" onClick={() => setAddGapOpen(false)}>Cancel</Button>
            <Button
              variant="primary"
              disabled={!newGap.concept.trim() || createGapMut.isPending}
              onClick={() => createGapMut.mutate()}
            >
              Add Gap
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <div>
            <Label>Concept / Topic</Label>
            <Input
              value={newGap.concept}
              onChange={(e) => setNewGap({ ...newGap, concept: e.target.value })}
              placeholder="e.g. Unit 2 Core Theorem / Case Analysis"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Subject</Label>
              <Select
                value={newGap.subject_id}
                onChange={(e) => setNewGap({ ...newGap, subject_id: e.target.value })}
              >
                <option value="">General</option>
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Severity</Label>
              <Select
                value={newGap.severity}
                onChange={(e) => setNewGap({ ...newGap, severity: e.target.value as typeof newGap.severity })}
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </Select>
            </div>
          </div>
          <div>
            <Label>Note (optional)</Label>
            <Textarea
              rows={2}
              value={newGap.description}
              onChange={(e) => setNewGap({ ...newGap, description: e.target.value })}
              placeholder="What specifically feels confusing?"
            />
          </div>
        </div>
      </Modal>

      {/* Per-Subject Strategy Modal */}
      <Modal
        open={!!editingSubject}
        onClose={() => setEditingSubject(null)}
        title={`Strategy: ${editingSubject?.name || ""}`}
        description="Leave any field on 'Inherit global' to use your main Adaptive Profile."
        footer={
          <>
            <Button variant="ghost" onClick={() => setEditingSubject(null)}>Cancel</Button>
            <Button variant="primary" onClick={() => upsertSubjMut.mutate()} disabled={upsertSubjMut.isPending}>
              Save Subject Override
            </Button>
          </>
        }
      >
        <div className="grid sm:grid-cols-2 gap-3">
          <div>
            <Label>Language Override</Label>
            <Input
              value={subjForm.preferred_language}
              onChange={(e) => setSubjForm({ ...subjForm, preferred_language: e.target.value })}
              placeholder="Inherit global (e.g. Hinglish)"
            />
          </div>
          <div>
            <Label>Default Teaching Mode</Label>
            <Select
              value={subjForm.default_teaching_mode}
              onChange={(e) => setSubjForm({ ...subjForm, default_teaching_mode: e.target.value })}
            >
              <option value="">Inherit global</option>
              {TEACHING_MODES.map((m) => (
                <option key={m.value} value={m.value}>{m.label}</option>
              ))}
            </Select>
          </div>
          <div>
            <Label>Complexity</Label>
            <Select
              value={subjForm.explanation_complexity}
              onChange={(e) => setSubjForm({ ...subjForm, explanation_complexity: e.target.value })}
            >
              <option value="">Inherit global</option>
              <option value="beginner">Beginner</option>
              <option value="intermediate">Intermediate</option>
              <option value="advanced">Advanced</option>
              <option value="exam_focused">Exam-Focused</option>
            </Select>
          </div>
          <div>
            <Label>Learning Pace</Label>
            <Select
              value={subjForm.learning_pace}
              onChange={(e) => setSubjForm({ ...subjForm, learning_pace: e.target.value })}
            >
              <option value="">Inherit global</option>
              <option value="slow">Slow</option>
              <option value="balanced">Balanced</option>
              <option value="fast">Fast</option>
            </Select>
          </div>
          <div>
            <Label>Teaching Style</Label>
            <Select
              value={subjForm.teaching_style}
              onChange={(e) => setSubjForm({ ...subjForm, teaching_style: e.target.value })}
            >
              <option value="">Inherit global</option>
              <option value="step_by_step">Step by step</option>
              <option value="examples_first">Examples first</option>
              <option value="concise">Concise</option>
              <option value="detailed">Detailed</option>
              <option value="socratic">Socratic</option>
            </Select>
          </div>
          <div>
            <Label>Exam Orientation</Label>
            <Select
              value={subjForm.exam_orientation}
              onChange={(e) => setSubjForm({ ...subjForm, exam_orientation: e.target.value })}
            >
              <option value="">Inherit global</option>
              <option value="conceptual">Conceptual</option>
              <option value="balanced">Balanced</option>
              <option value="marks_focused">Marks-Focused</option>
            </Select>
          </div>
          <div className="sm:col-span-2">
            <Label>Custom Subject Instructions (optional)</Label>
            <Textarea
              rows={2}
              value={subjForm.notes}
              onChange={(e) => setSubjForm({ ...subjForm, notes: e.target.value })}
              placeholder="e.g. Always include SI units and highlight common exam traps."
            />
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={resetOpen}
        onClose={() => setResetOpen(false)}
        onConfirm={() => resetMut.mutate()}
        title="Reset learned adaptive data?"
        description="Clears continuous learning signals, pending suggestions, and auto-detected gaps. Your explicit profile preferences stay intact."
        loading={resetMut.isPending}
      >
        <label className="mt-2 flex items-center gap-2 text-[12px] text-[var(--text-primary)] cursor-pointer">
          <input
            type="checkbox"
            checked={includeManualOnReset}
            onChange={(e) => setIncludeManualOnReset(e.target.checked)}
          />
          Also delete manually added knowledge gaps
        </label>
      </ConfirmDialog>
    </div>
  );
}
