import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  EyeOff,
  FilePlus2,
  FlaskConical,
  Loader2,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  Wrench,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type {
  CoachDataWarning,
  CoachTopicRecommendation,
  GamePlanResponse,
  PyqCoachResponse,
} from "@/types/pyqCoach";

const NOTES_BADGE: Record<string, { label: string; tone: "success" | "teal" | "warning" | "error" }> = {
  rich: { label: "Strong notes", tone: "success" },
  available: { label: "Notes ready", tone: "teal" },
  thin: { label: "Thin notes", tone: "warning" },
  missing: { label: "No notes", tone: "error" },
};

const BASIS_LABEL: Record<string, { label: string; tone: "accent" | "teal" | "warning" | "error" }> = {
  pyq_and_syllabus: { label: "PYQ + Syllabus", tone: "accent" },
  syllabus_inference: { label: "Important syllabus pick", tone: "teal" },
  weak_spot: { label: "Weak spot", tone: "error" },
  blind_spot: { label: "Blind spot", tone: "warning" },
};

export function StudyPlanTab({
  coach,
  subjectId,
  onPracticeTopic,
  onFixWarning,
}: {
  coach: PyqCoachResponse;
  subjectId?: string;
  onPracticeTopic: (topicId: string, topicTitle: string) => void;
  onFixWarning: (w: CoachDataWarning) => void;
}) {
  const navigate = useNavigate();
  const pushToast = useAppStore((s) => s.pushToast);
  const [expandedWarnings, setExpandedWarnings] = useState<Set<string>>(() => new Set());
  const [gamePlan, setGamePlan] = useState<GamePlanResponse | null>(null);

  const planMut = useMutation({
    mutationFn: (forceRefresh: boolean) => {
      const p = new URLSearchParams({
        subject_id: subjectId!,
        force_refresh: String(forceRefresh),
      });
      return api.post<GamePlanResponse>(`/pyq/intelligence/game-plan?${p.toString()}`);
    },
    onSuccess: (res) => {
      setGamePlan(res);
      pushToast({
        title: res.model_used === "local_coach" ? "1-Minute Game Plan ready" : "AI 1-Minute Game Plan ready",
        description: res.verified_claims_ok
          ? res.single_paper_mode
            ? "Uses your paper + syllabus to highlight key topics."
            : undefined
          : `Check number(s): ${res.unverified_numbers.join(", ")}`,
        variant: res.verified_claims_ok ? "success" : "info",
      });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not build game plan", description: err.message, variant: "error" });
    },
  });

  const openStudyChat = (rec: CoachTopicRecommendation) => {
    const p = new URLSearchParams();
    if (subjectId) p.set("subject", subjectId);
    if (rec.unit_id) p.set("unit", rec.unit_id);
    p.set("topic", rec.topic_id);
    p.set(
      "prompt",
      `Teach me "${rec.topic_title}" in exam-ready depth using my uploaded notes for this unit. Focus on core concepts, key formulas/points examiners expect, and give me 1 quick check question at the end.`
    );
    navigate(`/chat?${p.toString()}`);
  };

  const openUploadNotes = (unitId: string | null | undefined) => {
    const p = new URLSearchParams({ upload: "1" });
    if (subjectId) p.set("subject", subjectId);
    if (unitId) p.set("unit", unitId);
    navigate(`/library?${p.toString()}`);
  };

  const openVariationInChat = (
    title: string,
    sourceText: string,
    marks: number | null,
    unitId: string | null
  ) => {
    const p = new URLSearchParams({ mode: "exam" });
    if (subjectId) p.set("subject", subjectId);
    if (unitId) p.set("unit", unitId);
    const mStr = marks ? ` (${marks} marks)` : "";
    p.set(
      "prompt",
      `Using this past exam question on "${title}"${mStr} as a reference, create ONE genuinely new practice numerical/problem with different values and parameters. Present the new question clearly first, then provide a complete step-by-step worked solution below it:\n\n${sourceText}`
    );
    navigate(`/chat?${p.toString()}`);
  };

  const openCombinedChat = (
    topicId: string | null,
    topicTitle: string,
    unitId: string | null,
    sourceText: string
  ) => {
    const p = new URLSearchParams({ mode: "exam" });
    if (subjectId) p.set("subject", subjectId);
    if (unitId) p.set("unit", unitId);
    if (topicId) p.set("topic", topicId);
    p.set(
      "prompt",
      `Help me prepare for this exam pattern on "${topicTitle}" using my uploaded notes. Break down both the core concept and full exam-ready application steps, referencing this past question:\n\n${sourceText}`
    );
    navigate(`/chat?${p.toString()}`);
  };

  const renderTopicCard = (rec: CoachTopicRecommendation) => {
    const nb = NOTES_BADGE[rec.notes_quality] || NOTES_BADGE.missing;
    return (
      <div
        key={rec.topic_id}
        className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5 space-y-2.5"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                {rec.topic_title}
              </span>
              {rec.unit_label && (
                <Badge tone="neutral">{rec.unit_label.split(":")[0]}</Badge>
              )}
              <Badge tone={nb.tone}>{nb.label}</Badge>
              {rec.is_untested_syllabus && <Badge tone="warning">Not in uploaded PYQs</Badge>}
            </div>
            <ul className="space-y-0.5 text-[11.5px] text-[var(--text-secondary)]">
              {rec.reasons.map((r, i) => (
                <li key={i}>• {r}</li>
              ))}
            </ul>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]">
          <p className="text-[11.5px] font-medium text-[var(--text-primary)]">
            {rec.recommended_action}
          </p>
          <div className="flex flex-wrap items-center gap-1.5">
            {rec.notes_quality === "missing" && (
              <Button variant="secondary" size="sm" onClick={() => openUploadNotes(rec.unit_id)}>
                <FilePlus2 className="h-3.5 w-3.5" /> Upload notes
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={() => openStudyChat(rec)}>
              <MessageSquare className="h-3.5 w-3.5" /> Study in AI Chat
            </Button>
            {!rec.is_untested_syllabus && (
              <Button variant="primary" size="sm" onClick={() => onPracticeTopic(rec.topic_id, rec.topic_title)}>
                <BookOpen className="h-3.5 w-3.5" /> Practice PYQs
              </Button>
            )}
          </div>
        </div>
      </div>
    );
  };

  const { summary, data_warnings, start_here, marks_live, examiner_warnings, coaching } = coach;

  return (
    <div className="space-y-6">
      {/* 1. Exam data summary & actionable data warnings (quiet when clean!) */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--surface-subtle)] px-4 py-2.5">
          <p className="text-[13px] font-medium text-[var(--text-primary)]">
            {summary.summary_line}
          </p>
          {summary.single_paper_mode && (
            <Badge tone="teal">Single-paper mode</Badge>
          )}
        </div>

        {summary.repetition_note && (
          <p className="px-1 text-[12px] text-[var(--text-secondary)]">
            {summary.repetition_note}
          </p>
        )}

        {data_warnings.length > 0 && (
          <div className="rounded-[var(--radius-md)] border border-[var(--status-warning)]/35 bg-[var(--status-warning-soft)]/35 p-3.5 space-y-2">
            <div className="flex items-center gap-1.5 text-[12px] font-semibold text-[var(--text-primary)]">
              <Wrench className="h-3.5 w-3.5 text-[var(--status-warning)]" />
              <span>Quick fixes that improve your plan ({data_warnings.length})</span>
            </div>
            <div className="space-y-1.5">
              {data_warnings.slice(0, 4).map((w, idx) => (
                <div
                  key={`${w.code}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] bg-[var(--surface-panel)]/85 px-3 py-1.5 text-[12px]"
                >
                  <span className="text-[var(--text-primary)]">{w.message}</span>
                  <Button variant="secondary" size="sm" onClick={() => onFixWarning(w)}>
                    {w.action_label}
                  </Button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* 2. Start Here — Must Master, Blind Spots, Already Safe */}
      <section className="space-y-4">
        <div>
          <h3 className="text-[16px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
            Start Here
          </h3>
          <p className="text-[12.5px] text-[var(--text-secondary)]">
            Ranked by marks weight, paper frequency, your practice accuracy, notes availability, and exam timing.
          </p>
        </div>

        <div className="space-y-4">
          {/* Must Master First */}
          <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Target className="h-4 w-4 text-[var(--status-error)]" />
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  Must Master First
                </h4>
              </div>
              <Badge tone="error">{start_here.must_master.length}</Badge>
            </div>
            {start_here.must_master.length === 0 ? (
              <p className="text-[12.5px] text-[var(--text-tertiary)]">
                Map questions to syllabus topics or upload a paper to see your highest-payoff priorities.
              </p>
            ) : (
              <div className="space-y-2.5">
                {start_here.must_master.map(renderTopicCard)}
              </div>
            )}
          </div>

          <div className="grid lg:grid-cols-2 gap-4">
            {/* Blind Spots */}
            <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <EyeOff className="h-4 w-4 text-[var(--status-warning)]" />
                  <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                    Blind Spots
                  </h4>
                </div>
                <Badge tone="warning">{start_here.blind_spots.length}</Badge>
              </div>
              <p className="text-[11.5px] text-[var(--text-tertiary)]">
                Topics missing study notes or not yet seen in uploaded papers — don&apos;t leave surprises on exam day.
              </p>
              {start_here.blind_spots.length === 0 ? (
                <p className="text-[12px] text-[var(--status-success)]">
                  No major blind spots detected right now.
                </p>
              ) : (
                <div className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
                  {start_here.blind_spots.slice(0, 8).map((rec) => {
                    const nb = NOTES_BADGE[rec.notes_quality] || NOTES_BADGE.missing;
                    return (
                      <div
                        key={rec.topic_id}
                        className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-1.5"
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                            {rec.topic_title}
                          </span>
                          <Badge tone={nb.tone}>{nb.label}</Badge>
                        </div>
                        <p className="text-[11px] text-[var(--text-secondary)]">
                          {rec.reasons[0]}
                        </p>
                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {rec.notes_quality === "missing" && (
                            <Button variant="secondary" size="sm" onClick={() => openUploadNotes(rec.unit_id)}>
                              <FilePlus2 className="h-3 w-3" /> Upload notes
                            </Button>
                          )}
                          <Button variant="ghost" size="sm" onClick={() => openStudyChat(rec)}>
                            <MessageSquare className="h-3 w-3" /> Study in AI Chat
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Already Safe */}
            <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="h-4 w-4 text-[var(--status-success)]" />
                  <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                    Already Safe
                  </h4>
                </div>
                <Badge tone="success">{start_here.already_safe.length}</Badge>
              </div>
              <p className="text-[11.5px] text-[var(--text-tertiary)]">
                {start_here.safe_gate_note}
              </p>
              {start_here.already_safe.length === 0 ? (
                <p className="py-4 text-[12px] text-[var(--text-tertiary)]">
                  No topic has earned &ldquo;Already Safe&rdquo; yet. Practice questions inside Question Bank to confirm what you&apos;ve truly mastered.
                </p>
              ) : (
                <div className="space-y-2">
                  {start_here.already_safe.map((rec) => (
                    <div
                      key={rec.topic_id}
                      className="flex items-center justify-between gap-2 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2.5 text-[12px]"
                    >
                      <div className="min-w-0">
                        <p className="font-medium text-[var(--text-primary)] truncate">
                          {rec.topic_title}
                        </p>
                        <p className="text-[11px] text-[var(--text-tertiary)]">
                          {rec.mastery_pct}% accuracy across {rec.attempt_count} attempts
                        </p>
                      </div>
                      <Badge tone="success">Safe</Badge>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* 3. Where the Marks Live (honest wording + optional/mapping caveats) */}
      <section className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3.5">
        <div className="space-y-1">
          <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
            Where the Marks Live
          </h3>
          <p className="text-[13px] font-medium text-[var(--text-primary)]">
            {marks_live.headline}
          </p>
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-tertiary)]">
            <span>{marks_live.papers_analyzed} paper(s) analyzed</span>
            <span>·</span>
            <span>{marks_live.total_assessed_marks}M assessed total</span>
            <span>·</span>
            <span>Unit mapping: {marks_live.mapping_completeness_pct}% complete</span>
            {marks_live.unmapped_questions_count > 0 && (
              <Badge tone="warning">{marks_live.unmapped_questions_count} unmapped question(s)</Badge>
            )}
          </div>
          {marks_live.choice_note && (
            <p className="inline-flex items-center gap-1.5 text-[11.5px] text-[var(--status-warning)]">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              <span>{marks_live.choice_note}</span>
            </p>
          )}
        </div>

        {marks_live.units.length === 0 ? (
          <p className="text-[12px] text-[var(--text-tertiary)]">
            Add syllabus units in Workspace to see historical marks distribution across units.
          </p>
        ) : (
          <div className="space-y-2.5">
            {marks_live.units.map((u) => {
              const nb = NOTES_BADGE[u.notes_quality] || NOTES_BADGE.missing;
              return (
                <div key={u.unit_id} className="space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                    <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                      <span className="font-medium text-[var(--text-primary)] truncate">
                        {u.unit_label}
                      </span>
                      <Badge tone={nb.tone}>{nb.label}</Badge>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0">
                      <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                        {u.marks_share_pct}% ({u.marks_total}M · {u.question_count}q)
                      </span>
                      {u.notes_quality === "missing" && (
                        <button
                          type="button"
                          onClick={() => openUploadNotes(u.unit_id)}
                          className="text-[11px] font-medium text-[var(--accent-primary)] hover:underline cursor-pointer"
                        >
                          Upload notes
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--surface-inset)]">
                    <div
                      className="h-full rounded-full bg-[var(--accent-primary)] transition-all"
                      style={{ width: `${Math.min(100, Math.max(u.marks_share_pct > 0 ? 3 : 0, u.marks_share_pct))}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* 4. Examiner Warnings (strictly evidence-backed) */}
      <section className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Examiner Warnings
            </h3>
            <p className="text-[12px] text-[var(--text-tertiary)]">
              Generated only when concrete source questions back up the pattern.
            </p>
          </div>
          {examiner_warnings.length > 0 && (
            <Badge tone="warning">{examiner_warnings.length} verified pattern(s)</Badge>
          )}
        </div>

        {examiner_warnings.length === 0 ? (
          <p className="text-[12.5px] text-[var(--text-tertiary)]">
            {summary.single_paper_mode
              ? "No multi-topic compound questions found in this paper yet. Add a second paper to detect depth escalations, format shifts, and numerical variations."
              : "Not enough cross-paper evidence to flag examiner twists on these papers yet."}
          </p>
        ) : (
          <div className="space-y-2.5">
            {examiner_warnings.map((w) => {
              const open = expandedWarnings.has(w.id);
              const firstSrc = w.sources[0];
              return (
                <div
                  key={w.id}
                  className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5 space-y-2"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <AlertTriangle className="h-3.5 w-3.5 text-[var(--status-warning)] shrink-0" />
                        <span className="text-[13px] font-semibold text-[var(--text-primary)]">
                          {w.title}
                        </span>
                      </div>
                      <p className="text-[12px] text-[var(--text-secondary)]">{w.explanation}</p>
                      <p className="text-[12px] font-medium text-[var(--text-primary)]">{w.advice}</p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-[var(--border-subtle)]">
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedWarnings((prev) => {
                          const next = new Set(prev);
                          if (next.has(w.id)) next.delete(w.id);
                          else next.add(w.id);
                          return next;
                        })
                      }
                      className="inline-flex items-center gap-1 text-[11.5px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                    >
                      {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                      Evidence ({w.sources.length} question{w.sources.length === 1 ? "" : "s"})
                    </button>

                    <div className="flex flex-wrap gap-1.5">
                      {w.kind === "numerical_variation" && firstSrc && (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() =>
                            openVariationInChat(
                              w.topic_title || w.title,
                              firstSrc.question_text,
                              firstSrc.marks,
                              w.unit_id
                            )
                          }
                        >
                          <FlaskConical className="h-3.5 w-3.5" /> Generate fresh numerical
                        </Button>
                      )}
                      {firstSrc && (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() =>
                            openCombinedChat(
                              w.topic_id,
                              w.topic_title || w.title,
                              w.unit_id,
                              firstSrc.question_text
                            )
                          }
                        >
                          <MessageSquare className="h-3.5 w-3.5" /> Prepare in AI Chat
                        </Button>
                      )}
                    </div>
                  </div>

                  {open && (
                    <div className="space-y-2 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3">
                      {w.sources.map((s) => (
                        <div key={s.question_id} className="space-y-0.5 text-[12px]">
                          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10.5px] text-[var(--text-tertiary)]">
                            <span className="font-semibold text-[var(--text-primary)]">
                              {s.paper_label} · {s.question_number}
                              {s.sub_label || ""}
                            </span>
                            {s.marks !== null && <Badge tone="neutral">{s.marks}M</Badge>}
                            <span>{s.cognitive_level}</span>
                          </div>
                          <AcademicMarkdown content={s.question_text} className="text-[12px]" />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* 5. Your Coaching (unlocked only after sufficient practice evidence!) */}
      <section className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-[var(--accent-primary)]" />
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Your Coaching
            </h3>
          </div>
          <span className="text-[11px] font-mono text-[var(--text-tertiary)]">
            {coaching.total_attempts}/{coaching.min_attempts_required}+ attempts
          </span>
        </div>

        {/* Always show target exam pace if paper has duration + marks */}
        {coaching.time_budget.has_paper_timing && (
          <div className="grid sm:grid-cols-3 gap-2.5">
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
              <p className="text-[10.5px] font-mono uppercase text-[var(--text-tertiary)]">
                Recommended Target
              </p>
              <p className="mt-0.5 text-[17px] font-semibold tabular-nums text-[var(--text-primary)]">
                {coaching.time_budget.recommended_minutes_per_mark} min/mark
              </p>
              <p className="text-[10.5px] text-[var(--text-tertiary)]">
                {coaching.time_budget.paper_reference}
              </p>
            </div>
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
              <p className="text-[10.5px] font-mono uppercase text-[var(--text-tertiary)]">
                Your Actual Pace
              </p>
              <p className="mt-0.5 text-[17px] font-semibold tabular-nums text-[var(--text-primary)]">
                {coaching.time_budget.pacing_unlocked && coaching.time_budget.actual_avg_minutes_per_mark !== null
                  ? `${coaching.time_budget.actual_avg_minutes_per_mark} min/mark`
                  : "Locked"}
              </p>
              <p className="text-[10.5px] text-[var(--text-tertiary)]">
                {coaching.time_budget.pacing_unlocked
                  ? `From ${coaching.time_budget.timed_attempts_count} timed attempt(s)`
                  : `Need ${Math.max(0, coaching.time_budget.min_attempts_required - coaching.time_budget.timed_attempts_count)} more timed attempt(s)`}
              </p>
            </div>
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
              <p className="text-[10.5px] font-mono uppercase text-[var(--text-tertiary)]">
                Difference
              </p>
              <p className="mt-0.5 text-[17px] font-semibold tabular-nums text-[var(--text-primary)]">
                {coaching.time_budget.delta_minutes_per_mark !== null
                  ? `${coaching.time_budget.delta_minutes_per_mark > 0 ? "+" : ""}${coaching.time_budget.delta_minutes_per_mark} min/mark`
                  : "—"}
              </p>
              <p className="text-[10.5px] text-[var(--text-tertiary)]">
                {coaching.time_budget.caveat || "Rough pacing guide"}
              </p>
            </div>
          </div>
        )}

        {!coaching.coaching_unlocked ? (
          <p className="text-[12.5px] text-[var(--text-secondary)]">
            {coaching.unlock_message}
          </p>
        ) : (
          <div className="space-y-2.5">
            {coaching.time_budget.pacing_feedback && (
              <p className="rounded-[10px] border border-[var(--accent-primary)]/20 bg-[var(--accent-primary-soft)]/45 px-3 py-2 text-[12.5px] text-[var(--text-primary)]">
                {coaching.time_budget.pacing_feedback}
              </p>
            )}
            {coaching.mark_leaks.length > 0 && (
              <div className="grid md:grid-cols-2 gap-2.5">
                {coaching.mark_leaks.map((ml) => (
                  <div
                    key={ml.category}
                    className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                        {ml.label}
                      </span>
                      <Badge tone="warning">{ml.count}×</Badge>
                    </div>
                    <p className="text-[11.5px] text-[var(--text-secondary)]">{ml.advice}</p>
                    {ml.affected_topics.length > 0 && (
                      <p className="text-[10.5px] text-[var(--text-tertiary)]">
                        Seen on: {ml.affected_topics.join(", ")}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* 6. Optional 1-Minute Game Plan (LLM intelligence — works even on 1 paper!) */}
      <section className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="h-4 w-4 text-[var(--accent-primary)]" />
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Optional 1-Minute Game Plan
            </h3>
            {gamePlan && (
              <>
                {gamePlan.verified_claims_ok ? (
                  <Badge tone="success">
                    <ShieldCheck className="h-3 w-3 mr-0.5 inline" /> Claims checked
                  </Badge>
                ) : (
                  <Badge tone="warning">
                    <ShieldAlert className="h-3 w-3 mr-0.5 inline" /> Check: {gamePlan.unverified_numbers.join(", ")}
                  </Badge>
                )}
              </>
            )}
          </div>

          {subjectId ? (
            <div className="flex items-center gap-1.5">
              <Button
                variant="primary"
                size="sm"
                disabled={planMut.isPending}
                onClick={() => planMut.mutate(false)}
              >
                {planMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                {gamePlan ? "Reload Plan" : "Build 1-Minute Game Plan"}
              </Button>
              {gamePlan && (
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={planMut.isPending}
                  onClick={() => planMut.mutate(true)}
                  title="Regenerate plan"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </Button>
              )}
            </div>
          ) : (
            <span className="text-[11px] text-[var(--text-tertiary)]">
              Select a subject above to generate a plan.
            </span>
          )}
        </div>

        {!gamePlan ? (
          <p className="text-[12.5px] text-[var(--text-secondary)]">
            Uses your syllabus, available paper(s) — even just 1 paper — and weak spots to highlight the most important topics and give you a quick study order without inventing repeat counts.
          </p>
        ) : (
          <div className="space-y-3.5">
            <p className="text-[13.5px] font-medium text-[var(--text-primary)]">{gamePlan.headline}</p>

            {gamePlan.tonight_order.length > 0 && (
              <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-1.5">
                <p className="font-mono text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">
                  Suggested Order
                </p>
                <ol className="list-decimal list-inside space-y-1 text-[12.5px] text-[var(--text-primary)]">
                  {gamePlan.tonight_order.map((step, i) => (
                    <li key={i}>{step}</li>
                  ))}
                </ol>
              </div>
            )}

            {gamePlan.important_topics.length > 0 && (
              <div className="grid md:grid-cols-2 gap-2.5">
                {gamePlan.important_topics.map((pick, i) => {
                  const bm = BASIS_LABEL[pick.source_basis] || BASIS_LABEL.syllabus_inference;
                  return (
                    <div
                      key={i}
                      className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-1"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                          {pick.topic}
                        </span>
                        <Badge tone={bm.tone}>{bm.label}</Badge>
                      </div>
                      <AcademicMarkdown content={pick.why_it_matters} className="text-[12px] text-[var(--text-secondary)]" />
                      <p className="text-[11.5px] font-medium text-[var(--text-primary)]">
                        {pick.action_tip}
                      </p>
                    </div>
                  );
                })}
              </div>
            )}

            {gamePlan.watch_outs.length > 0 && (
              <div className="space-y-1 text-[12px] text-[var(--text-secondary)]">
                {gamePlan.watch_outs.map((wo, i) => (
                  <p key={i}>• {wo}</p>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
