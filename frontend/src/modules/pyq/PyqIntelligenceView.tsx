import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bookmark,
  ExternalLink,
  FileText,
  Filter,
  FlaskConical,
  Loader2,
  MessageSquare,
  PenLine,
  RefreshCw,
  Repeat2,
  Search,
  ShieldCheck,
  Sparkles,
  Tags,
  Trash2,
  Upload,
  Wand2,
  X,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Input, Select } from "@/components/ui/FormControls";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { Badge, Skeleton } from "@/components/ui/Primitives";
import { DuplicatesTab } from "@/modules/pyq/DuplicatesTab";
import { EditPyqPaperModal } from "@/modules/pyq/EditPyqPaperModal";
import { ImportPyqModal } from "@/modules/pyq/ImportPyqModal";
import { MappingDrawer } from "@/modules/pyq/MappingDrawer";
import { PracticeDrawer } from "@/modules/pyq/PracticeDrawer";
import { ReviewQueueTab } from "@/modules/pyq/ReviewQueueTab";
import { StudyPlanTab } from "@/modules/pyq/StudyPlanTab";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { SubjectDetail } from "@/types/api";
import type { PyqPaperItem, PyqQuestionItem } from "@/types/pyq";
import type { CoachDataWarning, PyqCoachResponse } from "@/types/pyqCoach";
import type { PyqDuplicatePair, PyqPaperVerification } from "@/types/pyqIntelligence";
import { formatRelativeDate } from "@/utils/format";

type SubTab = "plan" | "repeats" | "bank" | "papers";

export function PyqIntelligenceView({ subjectId }: { subjectId?: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);

  const [subTab, setSubTab] = useState<SubTab>("plan");
  const [papersMode, setPapersMode] = useState<"papers" | "fixes">("papers");
  const [focusQuestionId, setFocusQuestionId] = useState<string | null>(null);

  const [importOpen, setImportOpen] = useState(false);
  const [editPaperTarget, setEditPaperTarget] = useState<PyqPaperItem | null>(null);
  const [deletePaperTarget, setDeletePaperTarget] = useState<PyqPaperItem | null>(null);
  const [expandedPaperAudits, setExpandedPaperAudits] = useState<Set<string>>(() => new Set());

  // Question Bank filters & drawers
  const [qSearch, setQSearch] = useState("");
  const [qPaper, setQPaper] = useState("");
  const [qUnit, setQUnit] = useState("");
  const [qTopicId, setQTopicId] = useState("");
  const [qTopicTitle, setQTopicTitle] = useState("");
  const [qType, setQType] = useState("all");
  const [repeatsOnly, setRepeatsOnly] = useState(false);
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const [practiceQ, setPracticeQ] = useState<PyqQuestionItem | null>(null);
  const [mappingQ, setMappingQ] = useState<PyqQuestionItem | null>(null);

  const qs = subjectId ? `?subject_id=${encodeURIComponent(subjectId)}` : "";

  const { data: coach, isLoading: loadingCoach } = useQuery({
    queryKey: ["pyq-coach", subjectId || "all"],
    queryFn: () => api.get<PyqCoachResponse>(`/pyq/intelligence/coach${qs}`),
  });

  const { data: duplicates = [] } = useQuery({
    queryKey: ["pyq-duplicates", subjectId || "all"],
    queryFn: () => api.get<PyqDuplicatePair[]>(`/pyq/duplicates${qs}`),
    enabled: subTab === "repeats",
  });

  const { data: papers = [] } = useQuery({
    queryKey: ["pyq-papers", subjectId || "all"],
    queryFn: () => api.get<PyqPaperItem[]>(`/pyq/papers${qs}`),
  });

  const { data: subjDetail } = useQuery({
    queryKey: ["subject", subjectId],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${subjectId}`),
    enabled: !!subjectId,
  });

  const bankParams = new URLSearchParams();
  if (subjectId) bankParams.set("subject_id", subjectId);
  if (qPaper) bankParams.set("paper_id", qPaper);
  if (qUnit) bankParams.set("unit_id", qUnit);
  if (qTopicId) bankParams.set("topic_id", qTopicId);
  if (qType !== "all") bankParams.set("question_type", qType);
  if (repeatsOnly) bankParams.set("repeats_only", "true");
  if (flaggedOnly) bankParams.set("flagged_only", "true");
  if (qSearch.trim()) bankParams.set("search", qSearch.trim());

  const { data: questions = [] } = useQuery({
    queryKey: ["pyq-questions", bankParams.toString()],
    queryFn: () => api.get<PyqQuestionItem[]>(`/pyq/questions?${bankParams.toString()}`),
    enabled: subTab === "bank",
  });

  const invalidatePyq = () => {
    queryClient.invalidateQueries({ queryKey: ["pyq-coach"] });
    queryClient.invalidateQueries({ queryKey: ["pyq-duplicates"] });
    queryClient.invalidateQueries({ queryKey: ["pyq-overview"] });
    queryClient.invalidateQueries({ queryKey: ["pyq-analytics"] });
    queryClient.invalidateQueries({ queryKey: ["pyq-papers"] });
    queryClient.invalidateQueries({ queryKey: ["pyq-questions"] });
    queryClient.invalidateQueries({ queryKey: ["pyq-review-queue"] });
    queryClient.invalidateQueries({ queryKey: ["adaptive-gaps"] });
    queryClient.invalidateQueries({ queryKey: ["adaptive-overview"] });
  };

  const reclusterMut = useMutation({
    mutationFn: async (): Promise<{
      questions_embedded: number;
      clusters_found: number;
      duplicates_found?: number;
    } | null> => {
      if (!subjectId) return null;
      return api.post(`/pyq/subjects/${subjectId}/recluster`);
    },
    onSuccess: (res) => {
      invalidatePyq();
      if (res) {
        pushToast({
          title: "Repeats refreshed",
          description: `Found ${res.duplicates_found ?? 0} repeated question pair(s).`,
          variant: "success",
        });
      }
    },
  });

  const deletePaperMut = useMutation({
    mutationFn: (id: string) => api.delete(`/pyq/papers/${id}`),
    onSuccess: () => {
      setDeletePaperTarget(null);
      invalidatePyq();
      pushToast({ title: "PYQ paper deleted", variant: "info" });
    },
  });

  const verifyPaperMut = useMutation({
    mutationFn: (paperId: string) => api.post<PyqPaperVerification>(`/pyq/papers/${paperId}/verify`),
    onSuccess: (res) => {
      invalidatePyq();
      pushToast({ title: `Verified ${res.paper_label}`, variant: "success" });
    },
  });

  const toggleFlagMut = useMutation({
    mutationFn: ({ id, flagged }: { id: string; flagged: boolean }) =>
      api.patch<PyqQuestionItem>(`/pyq/questions/${id}`, { is_flagged_revision: flagged }),
    onSuccess: (updated) => {
      invalidatePyq();
      if (practiceQ?.id === updated.id) setPracticeQ(updated);
    },
  });

  const reimportPaperMut = useMutation({
    mutationFn: (paper: PyqPaperItem) =>
      api.post<{ questions_saved: number; embedded_count: number; clusters_found: number }>(
        `/pyq/papers/${paper.id}/reimport`
      ),
    onMutate: (paper) => {
      const store = useAppStore.getState();
      store.setActiveTask({
        id: `pyq-auto-${paper.document_id?.slice(0, 8) || paper.id.slice(0, 8)}`,
        kind: "pyq",
        title: "Re-importing & auditing PYQ paper",
        filename: paper.document_name || paper.title,
        stageKey: "read",
        stageMessage: "Re-reading Library pages & auditing marks…",
        progress: 24,
        techMeta: { engine: "Library reuse + AI Refine" },
      });
      store.setProcessModalOpen(true);
    },
    onSuccess: (res) => {
      invalidatePyq();
      pushToast({ title: `Re-imported ${res.questions_saved} question(s)`, variant: "success" });
    },
    onError: (err: Error) => {
      useAppStore.getState().patchActiveTask({ error: err.message, done: true, progress: 0 });
      pushToast({ title: "Re-import failed", description: err.message, variant: "error" });
    },
  });

  const autoRepairPaperMut = useMutation({
    mutationFn: (paperId: string) =>
      api.post<{ fixes_applied: string[]; remaining_issues: number; clusters_found: number }>(
        `/pyq/papers/${paperId}/auto-repair`
      ),
    onSuccess: (res) => {
      invalidatePyq();
      pushToast({
        title: res.fixes_applied.length > 0 ? "Auto-repair applied" : "Paper looks clean",
        description: res.fixes_applied.join(" · ") || `${res.remaining_issues} notice(s) left.`,
        variant: res.fixes_applied.length > 0 ? "success" : "info",
      });
    },
    onError: (err: Error) => {
      pushToast({ title: "Auto-repair failed", description: err.message, variant: "error" });
    },
  });

  const solveInChat = (q: PyqQuestionItem) => {
    const marksClause = q.marks
      ? ` sized for a ${q.marks}-mark exam answer (clear structure, key terms, equations/diagrams where helpful)`
      : " in exam-ready format";
    const paperRef = q.paper_label || (q.exam_year ? String(q.exam_year) : "");
    const pNote = paperRef ? ` [${paperRef} · ${q.question_number}${q.sub_label || ""}]` : "";
    const prompt = `Write a model exam answer${marksClause} grounded in my notes for this past question${pNote}:\n\n${q.question_text}`;
    const p = new URLSearchParams({ subject: q.subject_id, mode: "exam", prompt });
    if (q.unit_id) p.set("unit", q.unit_id);
    if (q.topic_id) p.set("topic", q.topic_id);
    navigate(`/chat?${p.toString()}`);
  };

  const generateFreshNumerical = (q: PyqQuestionItem) => {
    const marksNote = q.marks ? ` (${q.marks} marks)` : "";
    const prompt = `Using this past question${marksNote} as reference, generate ONE genuinely new practice numerical/problem with different numbers and values. Show the new problem first, then give the step-by-step worked solution below it:\n\n${q.question_text}`;
    const p = new URLSearchParams({ subject: q.subject_id, mode: "exam", prompt });
    if (q.unit_id) p.set("unit", q.unit_id);
    if (q.topic_id) p.set("topic", q.topic_id);
    navigate(`/chat?${p.toString()}`);
  };

  const handlePracticeTopic = (topicId: string, topicTitle: string) => {
    setQTopicId(topicId);
    setQTopicTitle(topicTitle);
    setQPaper("");
    setQUnit("");
    setSubTab("bank");
  };

  const handleFixWarning = (w: CoachDataWarning) => {
    if (w.fix_kind === "edit_paper" && w.paper_id) {
      const target = papers.find((p) => p.id === w.paper_id);
      if (target) {
        setEditPaperTarget(target);
        return;
      }
    }
    setFocusQuestionId(w.question_id);
    setPapersMode("fixes");
    setSubTab("papers");
  };

  if (loadingCoach || !coach) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const paperWarnings = coach.data_warnings.filter((w) => w.fix_kind === "edit_paper");
  const questionWarnings = coach.data_warnings.filter((w) => w.fix_kind === "fix_question");
  const paperIssueCount = paperWarnings.length;
  const questionIssueCount = questionWarnings.length;
  const issueCount = paperIssueCount + questionIssueCount;
  const practiceTargetMpm = practiceQ
    ? coach.target_minutes_per_mark_by_paper[practiceQ.paper_id] ?? coach.coaching.time_budget.recommended_minutes_per_mark
    : null;

  return (
    <div className="space-y-5">
      {/* 4 Focused Student Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex flex-wrap rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5 text-[12px]">
          {(
            [
              { id: "plan", label: "Study Plan", sub: undefined },
              { id: "repeats", label: "Repeated Questions", sub: coach.summary.repeats_count || undefined },
              { id: "bank", label: "Question Bank", sub: coach.summary.questions_count || undefined },
              { id: "papers", label: "Papers & Fixes", sub: issueCount > 0 ? issueCount : coach.summary.papers_count || undefined, warn: issueCount > 0 },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setSubTab(t.id)}
              className={`inline-flex items-center gap-1.5 rounded-[7px] px-3 py-1.5 font-medium cursor-pointer transition-colors ${
                subTab === t.id
                  ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                  : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <span>{t.label}</span>
              {t.sub !== undefined && (
                <span
                  className={`font-mono text-[10px] ${
                    "warn" in t && t.warn
                      ? "rounded-full bg-[var(--status-warning-soft)] px-1.5 text-[var(--status-warning)] font-semibold"
                      : "opacity-70"
                  }`}
                >
                  {t.sub}
                </span>
              )}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          {subjectId && coach.summary.questions_count >= 2 && (
            <Button
              variant="secondary"
              size="sm"
              disabled={reclusterMut.isPending}
              onClick={() => reclusterMut.mutate()}
              title="Refresh cross-paper repeat detection"
            >
              {reclusterMut.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Refresh repeats
            </Button>
          )}
          <Button variant="primary" size="sm" onClick={() => setImportOpen(true)}>
            <Upload className="h-3.5 w-3.5" /> Import Paper
          </Button>
        </div>
      </div>

      {coach.summary.papers_count === 0 ? (
        <div className="surface-panel rounded-[var(--radius-md)] p-10 text-center space-y-3">
          <Sparkles className="mx-auto h-7 w-7 text-[var(--accent-primary)]" />
          <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
            Import your first question paper
          </h3>
          <p className="mx-auto max-w-md text-[12.5px] text-[var(--text-secondary)]">
            Even <strong>1 paper</strong> unlocks your personalized Study Plan, unit marks guide, pacing targets, and 1-Minute Game Plan. Add a 2nd paper later to catch repeats and examiner twists.
          </p>
          <Button variant="primary" size="sm" onClick={() => setImportOpen(true)}>
            <Upload className="h-3.5 w-3.5" /> Import First Paper
          </Button>
        </div>
      ) : null}

      {/* ---- 1. STUDY PLAN ---- */}
      {subTab === "plan" && coach.summary.papers_count > 0 && (
        <StudyPlanTab
          coach={coach}
          subjectId={subjectId}
          onPracticeTopic={handlePracticeTopic}
          onFixWarning={handleFixWarning}
        />
      )}

      {/* ---- 2. REPEATED QUESTIONS ---- */}
      {subTab === "repeats" && (
        <DuplicatesTab
          duplicates={duplicates}
          papersCount={coach.summary.papers_count}
          subjectId={subjectId}
        />
      )}

      {/* ---- 3. QUESTION BANK ---- */}
      {subTab === "bank" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-tertiary)]" />
              <Input
                value={qSearch}
                onChange={(e) => setQSearch(e.target.value)}
                placeholder="Search question wording…"
                className="h-8 pl-8 text-[12px]"
              />
            </div>
            <Select aria-label="Filter by paper" value={qPaper} onChange={(e) => setQPaper(e.target.value)} className="h-8 w-[180px]">
              <option value="">All papers</option>
              {papers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.paper_label || p.title}
                </option>
              ))}
            </Select>
            {subjDetail && (
              <Select value={qUnit} onChange={(e) => setQUnit(e.target.value)} className="h-8 w-[145px]">
                <option value="">All units</option>
                {subjDetail.units.map((u) => (
                  <option key={u.id} value={u.id}>
                    Unit {u.unit_number}: {u.title}
                  </option>
                ))}
              </Select>
            )}
            <Select value={qType} onChange={(e) => setQType(e.target.value)} className="h-8 w-[135px]">
              <option value="all">All types</option>
              <option value="numerical">Numerical</option>
              <option value="derivation">Derivation</option>
              <option value="definition">Definition</option>
              <option value="short_answer">Short Answer</option>
              <option value="long_answer">Long Answer</option>
              <option value="comparison">Comparison</option>
              <option value="mcq">MCQ</option>
              <option value="diagram">Diagram</option>
            </Select>
            <button
              type="button"
              onClick={() => setRepeatsOnly((v) => !v)}
              className={`inline-flex h-8 items-center gap-1 rounded-[var(--radius-xs)] border px-2.5 text-[11.5px] font-medium cursor-pointer transition-colors ${
                repeatsOnly
                  ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
                  : "border-[var(--border-default)] bg-[var(--surface-panel)] text-[var(--text-secondary)]"
              }`}
            >
              <Repeat2 className="h-3.5 w-3.5" /> Repeats
            </button>
            <button
              type="button"
              onClick={() => setFlaggedOnly((v) => !v)}
              className={`inline-flex h-8 items-center gap-1 rounded-[var(--radius-xs)] border px-2.5 text-[11.5px] font-medium cursor-pointer transition-colors ${
                flaggedOnly
                  ? "border-[var(--status-warning)] bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
                  : "border-[var(--border-default)] bg-[var(--surface-panel)] text-[var(--text-secondary)]"
              }`}
            >
              <Bookmark className="h-3.5 w-3.5" /> Flagged
            </button>
          </div>

          {qTopicId && (
            <div className="flex items-center gap-2 text-[12px]">
              <Badge tone="accent">
                Topic: {qTopicTitle || "Selected topic"}
                <button
                  type="button"
                  onClick={() => {
                    setQTopicId("");
                    setQTopicTitle("");
                  }}
                  className="ml-1.5 inline-flex cursor-pointer"
                  aria-label="Clear topic filter"
                >
                  <X className="h-3 w-3" />
                </button>
              </Badge>
            </div>
          )}

          {questions.length === 0 ? (
            <div className="surface-panel rounded-[var(--radius-md)] p-8 text-center text-[12.5px] text-[var(--text-tertiary)]">
              <Filter className="mx-auto mb-2 h-5 w-5" />
              No questions match these filters.
            </div>
          ) : (
            <div className="space-y-2.5">
              {questions.map((q) => {
                const isApplied = ["numerical", "derivation", "programming"].includes(q.question_type);
                return (
                  <div key={q.id} className="surface-panel rounded-[var(--radius-md)] p-4 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-[11px] font-semibold text-[var(--text-primary)]">
                          {q.paper_label || q.exam_year || "PYQ"} · {q.question_number}
                          {q.sub_label || ""}
                        </span>
                        {q.marks !== null && <Badge tone="neutral">{q.marks}M</Badge>}
                        <Badge tone="neutral">{q.question_type.replace("_", " ")}</Badge>
                        {q.repeat_count > 1 && <Badge tone="accent">Repeated ×{q.repeat_count}</Badge>}
                        {q.mapped_topics && q.mapped_topics.length > 0
                          ? q.mapped_topics.slice(0, 2).map((mt) => (
                              <Badge key={mt.id} tone={mt.mapping_source === "manual" ? "teal" : "neutral"}>
                                {mt.subtopic_title || mt.topic_title || "Mapped"}
                              </Badge>
                            ))
                          : q.topic_title && (
                              <span className="text-[11px] text-[var(--text-tertiary)]">{q.topic_title}</span>
                            )}
                        {q.last_rating && (
                          <Badge
                            tone={
                              q.last_rating === "got_it"
                                ? "success"
                                : q.last_rating === "missed"
                                ? "error"
                                : "warning"
                            }
                          >
                            {q.last_rating.replace("_", " ")}
                          </Badge>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => toggleFlagMut.mutate({ id: q.id, flagged: !q.is_flagged_revision })}
                          title="Flag for revision"
                          className={`p-1.5 rounded-md cursor-pointer transition-colors ${
                            q.is_flagged_revision
                              ? "text-[var(--status-warning)] bg-[var(--status-warning-soft)]"
                              : "text-[var(--text-tertiary)] hover:bg-[var(--surface-hover)]"
                          }`}
                        >
                          <Bookmark className="h-3.5 w-3.5" />
                        </button>
                        <Button variant="ghost" size="sm" onClick={() => setMappingQ(q)} title="Map syllabus topics">
                          <Tags className="h-3.5 w-3.5" /> Map
                        </Button>
                        {isApplied && (
                          <Button variant="secondary" size="sm" onClick={() => generateFreshNumerical(q)} title="Generate a fresh numerical variation">
                            <FlaskConical className="h-3.5 w-3.5" /> New variation
                          </Button>
                        )}
                        <Button variant="secondary" size="sm" onClick={() => setPracticeQ(q)}>
                          Practice
                        </Button>
                        <Button variant="primary" size="sm" onClick={() => solveInChat(q)}>
                          <MessageSquare className="h-3.5 w-3.5" /> Model answer
                        </Button>
                      </div>
                    </div>
                    <AcademicMarkdown content={q.question_text} className="text-[13.5px]" />
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ---- 4. PAPERS & FIXES ---- */}
      {subTab === "papers" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="inline-flex rounded-[8px] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5 text-[12px]">
              <button
                type="button"
                onClick={() => setPapersMode("papers")}
                className={`rounded-[6px] px-3 py-1 font-medium cursor-pointer ${
                  papersMode === "papers"
                    ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                    : "text-[var(--text-tertiary)]"
                }`}
              >
                Uploaded Papers ({papers.length})
              </button>
              <button
                type="button"
                onClick={() => setPapersMode("fixes")}
                className={`rounded-[6px] px-3 py-1 font-medium cursor-pointer ${
                  papersMode === "fixes"
                    ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                    : "text-[var(--text-tertiary)]"
                }`}
              >
                Fix Issues{issueCount > 0 ? ` (${issueCount})` : ""}
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
              <Badge tone={paperIssueCount > 0 ? "warning" : "success"}>
                Paper issues: {paperIssueCount}
              </Badge>
              <Badge tone={questionIssueCount > 0 ? "warning" : "success"}>
                Question issues: {questionIssueCount}
              </Badge>
            </div>
          </div>

          {papersMode === "fixes" ? (
            <div className="space-y-4">
              {paperWarnings.length > 0 && (
                <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-2.5 border border-[var(--status-warning)]/35">
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                      Paper-level issues ({paperWarnings.length})
                    </h4>
                    <Badge tone="warning">Fix metadata</Badge>
                  </div>
                  <div className="space-y-1.5">
                    {paperWarnings.map((w, idx) => (
                      <div
                        key={`pw-${w.code}-${idx}`}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] bg-[var(--bg-canvas)] px-3 py-2 text-[12px]"
                      >
                        <span className="text-[var(--text-primary)]">{w.message}</span>
                        <Button variant="secondary" size="sm" onClick={() => handleFixWarning(w)}>
                          {w.action_label}
                        </Button>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h4 className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                    Question-level issues ({questionIssueCount})
                  </h4>
                </div>
                <ReviewQueueTab
                  subjectId={subjectId}
                  papers={papers}
                  defaultStatus="issues_only"
                  focusQuestionId={focusQuestionId}
                  hasPaperIssues={paperIssueCount > 0}
                  onChanged={invalidatePyq}
                />
              </div>
            </div>
          ) : (
            <div className="grid md:grid-cols-2 gap-3.5">
              {papers.map((p) => {
                const auditCount = p.audit_issue_count || 0;
                const auditExpanded = expandedPaperAudits.has(p.id);
                const vStatus = p.verification_status || "needs_review";
                return (
                  <div key={p.id} className="surface-panel rounded-[var(--radius-md)] p-4 space-y-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {p.exam_year ? (
                            <Badge tone="accent">{p.exam_year}</Badge>
                          ) : (
                            <Badge tone="warning">Missing year</Badge>
                          )}
                          {p.exam_name && <Badge tone="neutral">{p.exam_name}</Badge>}
                          <Badge tone="teal">{p.question_count}q</Badge>
                          {p.extracted_marks_sum !== undefined && (
                            p.marks_status === "with_choices" && p.total_marks ? (
                              <span title={p.choice_summary || "Paper includes internal choice questions"}>
                                <Badge tone="teal">
                                  {p.printed_marks_sum ?? p.extracted_marks_sum}M printed · {p.total_marks}M max (choices)
                                </Badge>
                              </span>
                            ) : p.marks_status === "mismatch" && p.total_marks ? (
                              <span title={p.choice_summary || "Marks exceed total without detected choice rules"}>
                                <Badge tone="error">
                                  {p.printed_marks_sum ?? p.extracted_marks_sum}M / {p.total_marks}M · check marks
                                </Badge>
                              </span>
                            ) : p.marks_status === "incomplete" && p.total_marks ? (
                              <span title={p.choice_summary || "Marks below paper total"}>
                                <Badge tone="warning">
                                  {p.printed_marks_sum ?? p.extracted_marks_sum}M / {p.total_marks}M · incomplete
                                </Badge>
                              </span>
                            ) : (
                              <Badge tone="neutral">
                                {p.printed_marks_sum ?? p.extracted_marks_sum}M{p.total_marks ? ` / ${p.total_marks}M` : " printed"}
                              </Badge>
                            )
                          )}
                          {vStatus === "verified" && <Badge tone="success">Verified</Badge>}
                          {auditCount > 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedPaperAudits((prev) => {
                                  const next = new Set(prev);
                                  if (next.has(p.id)) next.delete(p.id);
                                  else next.add(p.id);
                                  return next;
                                })
                              }
                              className="cursor-pointer"
                            >
                              <Badge tone="warning">
                                <AlertTriangle className="h-3 w-3 mr-0.5 inline" /> {auditCount} notice{auditCount === 1 ? "" : "s"}
                              </Badge>
                            </button>
                          )}
                        </div>
                        <h4 className="mt-1 text-[14px] font-semibold text-[var(--text-primary)] truncate">
                          {p.title}
                        </h4>
                        <p className="text-[11px] text-[var(--text-tertiary)]">
                          {p.subject_name || "Subject"} · {formatRelativeDate(p.created_at)}
                        </p>
                        {p.choice_summary && p.marks_status === "with_choices" && (
                          <p className="mt-0.5 text-[11px] text-[var(--accent-secondary)]">
                            {p.choice_summary}
                          </p>
                        )}
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        {vStatus !== "verified" && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={verifyPaperMut.isPending}
                            onClick={() => verifyPaperMut.mutate(p.id)}
                            title="Mark paper verified"
                          >
                            <ShieldCheck className="h-3.5 w-3.5 text-[var(--status-success)]" />
                          </Button>
                        )}
                        <Button variant="secondary" size="sm" onClick={() => setEditPaperTarget(p)} title="Edit paper details & questions">
                          <PenLine className="h-3.5 w-3.5" /> Edit
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={autoRepairPaperMut.isPending}
                          onClick={() => autoRepairPaperMut.mutate(p.id)}
                          title="Auto-repair formatting & marks (0 tokens)"
                        >
                          <Wand2 className={`h-3.5 w-3.5 text-[var(--accent-secondary)] ${autoRepairPaperMut.isPending ? "animate-pulse" : ""}`} />
                        </Button>
                        {p.document_id && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={reimportPaperMut.isPending}
                            onClick={() => reimportPaperMut.mutate(p)}
                            title="Re-import from Library"
                          >
                            <RefreshCw className={`h-3.5 w-3.5 ${reimportPaperMut.isPending ? "animate-spin" : ""}`} />
                          </Button>
                        )}
                        <Button variant="ghost" size="sm" onClick={() => setDeletePaperTarget(p)} title="Delete paper">
                          <Trash2 className="h-3.5 w-3.5 text-[var(--status-error)]" />
                        </Button>
                      </div>
                    </div>

                    {(p.completeness_issues?.length || 0) > 0 && (
                      <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-2 space-y-0.5 text-[11px] text-[var(--text-secondary)]">
                        {p.completeness_issues!.map((msg, i) => (
                          <p key={i}>• {msg}</p>
                        ))}
                      </div>
                    )}

                    {auditExpanded && (p.audit_issues?.length || 0) > 0 && (
                      <div className="rounded-[10px] border border-[var(--status-warning)]/30 bg-[var(--status-warning-soft)]/40 p-2.5 space-y-1">
                        {p.audit_issues!.map((iss, idx) => (
                          <p key={idx} className="text-[11.5px] text-[var(--text-primary)]">
                            <span className="font-mono text-[10px] uppercase mr-1.5 opacity-75">[{iss.severity}]</span>
                            <AcademicMarkdown inline content={iss.message} />
                          </p>
                        ))}
                      </div>
                    )}

                    <div className="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)] text-[11.5px]">
                      {p.document_id ? (
                        <Link
                          to={`/library?doc=${p.document_id}`}
                          className="inline-flex items-center gap-1 text-[var(--accent-primary)] hover:underline"
                        >
                          <FileText className="h-3.5 w-3.5" /> Original file <ExternalLink className="h-3 w-3" />
                        </Link>
                      ) : (
                        <span className="text-[var(--text-tertiary)]">Imported via text</span>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          setQPaper(p.id);
                          setSubTab("bank");
                        }}
                        className="font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                      >
                        Browse questions →
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      <PracticeDrawer
        question={practiceQ}
        open={!!practiceQ}
        targetMinutesPerMark={practiceTargetMpm}
        onClose={() => setPracticeQ(null)}
        onLogged={invalidatePyq}
        onSolveInChat={solveInChat}
      />

      <MappingDrawer
        question={mappingQ}
        open={!!mappingQ}
        onClose={() => setMappingQ(null)}
        onSaved={invalidatePyq}
      />

      <ImportPyqModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        defaultSubjectId={subjectId}
        onSuccess={invalidatePyq}
      />

      <EditPyqPaperModal
        paper={editPaperTarget}
        open={!!editPaperTarget}
        onClose={() => setEditPaperTarget(null)}
        onSaved={invalidatePyq}
      />

      <ConfirmDialog
        open={!!deletePaperTarget}
        onClose={() => setDeletePaperTarget(null)}
        onConfirm={() => deletePaperTarget && deletePaperMut.mutate(deletePaperTarget.id)}
        title="Delete PYQ paper?"
        description={`"${deletePaperTarget?.title}" and its extracted questions will be deleted. The original file in Library stays untouched.`}
        loading={deletePaperMut.isPending}
      />
    </div>
  );
}
