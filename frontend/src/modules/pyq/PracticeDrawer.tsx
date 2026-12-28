import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { MessageSquare, Pause, Play, RotateCcw } from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Input, Label, Textarea } from "@/components/ui/FormControls";
import { Drawer } from "@/components/ui/Overlay";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { PyqQuestionItem, PyqSelfRating } from "@/types/pyq";
import { MISTAKE_OPTIONS, type MistakeCategory } from "@/types/pyqIntelligence";

function formatClock(totalSeconds: number): string {
  const m = Math.floor(totalSeconds / 60);
  const s = totalSeconds % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function PracticeDrawer({
  question,
  open,
  targetMinutesPerMark,
  onClose,
  onLogged,
  onSolveInChat,
}: {
  question: PyqQuestionItem | null;
  open: boolean;
  targetMinutesPerMark?: number | null;
  onClose: () => void;
  onLogged: () => void;
  onSolveInChat: (q: PyqQuestionItem) => void;
}) {
  const pushToast = useAppStore((s) => s.pushToast);
  const [answer, setAnswer] = useState("");
  const [marksObtained, setMarksObtained] = useState("");
  const [confidence, setConfidence] = useState<number>(3);
  const [mistake, setMistake] = useState<MistakeCategory | "">("");
  const [showSolution, setShowSolution] = useState(false);

  const [elapsed, setElapsed] = useState(0);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    if (!open) {
      setRunning(false);
      return;
    }
    setAnswer("");
    setMarksObtained("");
    setConfidence(3);
    setMistake("");
    setShowSolution(false);
    setElapsed(0);
    setRunning(true);
  }, [open, question?.id]);

  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => setElapsed((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [running]);

  const attemptMut = useMutation({
    mutationFn: (rating: PyqSelfRating) =>
      api.post<{ gap_created: boolean }>(`/pyq/questions/${question!.id}/attempts`, {
        user_answer: answer.trim() || null,
        self_rating: rating,
        marks_obtained: marksObtained.trim() !== "" ? Number(marksObtained) : null,
        max_marks: question!.marks ?? null,
        time_taken_seconds: elapsed > 0 ? elapsed : null,
        confidence_rating: confidence,
        mistake_category: mistake || null,
      }),
    onSuccess: (res, rating) => {
      setRunning(false);
      onLogged();
      pushToast({
        title:
          rating === "got_it"
            ? "Attempt logged: Got it"
            : rating === "partial"
            ? "Attempt logged: Partial"
            : "Attempt logged: Missed (flagged)",
        description: res.gap_created
          ? "Updated your Knowledge Gaps in Settings → Adaptive Learning."
          : elapsed > 0
          ? `Recorded in ${formatClock(elapsed)}.`
          : undefined,
        variant: rating === "got_it" ? "success" : "info",
      });
      onClose();
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not log attempt", description: err.message, variant: "error" });
    },
  });

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={
        question
          ? `${question.paper_label || question.exam_year || "PYQ"} · ${question.question_number}${question.sub_label || ""}${
              question.marks ? ` (${question.marks}M)` : ""
            }`
          : "Practice"
      }
      subtitle={question?.topic_title || question?.unit_label || undefined}
    >
      {question && (
        <div className="p-5 space-y-4">
          <div className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4">
            <AcademicMarkdown content={question.question_text} className="text-[14px]" />
          </div>

          {/* Stopwatch + Marks + Confidence */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 rounded-[12px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)] p-3">
            <div className="space-y-1">
              <Label>Timer</Label>
              <div className="flex items-center gap-1.5">
                <span className="font-mono text-[16px] font-semibold tabular-nums text-[var(--text-primary)]">
                  {formatClock(elapsed)}
                </span>
                <button
                  type="button"
                  onClick={() => setRunning((r) => !r)}
                  className="rounded-md p-1 text-[var(--text-secondary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                  aria-label={running ? "Pause timer" : "Start timer"}
                >
                  {running ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                </button>
                <button
                  type="button"
                  onClick={() => setElapsed(0)}
                  className="rounded-md p-1 text-[var(--text-secondary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                  aria-label="Reset timer"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
              </div>
              {targetMinutesPerMark && question.marks ? (
                <p className="text-[10.5px] font-mono text-[var(--text-tertiary)]">
                  Target: ~{Math.max(1, Math.round(targetMinutesPerMark * question.marks))} min ({targetMinutesPerMark}m/M)
                </p>
              ) : null}
            </div>

            <div className="space-y-1">
              <Label>Marks Obtained {question.marks ? `(/${question.marks})` : ""}</Label>
              <Input
                type="number"
                min={0}
                max={question.marks || 200}
                step={0.5}
                value={marksObtained}
                onChange={(e) => setMarksObtained(e.target.value)}
                placeholder="e.g. 4"
                className="h-8 text-[12px]"
              />
            </div>

            <div className="space-y-1">
              <Label>Confidence (1–5)</Label>
              <div className="flex gap-1">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => setConfidence(n)}
                    className={`h-8 w-8 rounded-[7px] border font-mono text-[12px] cursor-pointer transition-colors ${
                      confidence === n
                        ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)] font-semibold"
                        : "border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)]"
                    }`}
                  >
                    {n}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div>
            <Label>Your Draft Answer (optional)</Label>
            <Textarea
              rows={4}
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder="Outline key points, formulas, or steps…"
            />
          </div>

          <div className="space-y-1.5">
            <Label>Mistake Memory (optional — helps pinpoint mark leaks)</Label>
            <div className="flex flex-wrap gap-1.5">
              {MISTAKE_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setMistake((prev) => (prev === opt.value ? "" : opt.value))}
                  className={`rounded-full border px-2.5 py-1 text-[11px] font-medium cursor-pointer transition-colors ${
                    mistake === opt.value
                      ? "border-[var(--status-warning)] bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
                      : "border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:border-[var(--border-default)]"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {question.solution_notes && (
            <div className="space-y-2">
              <Button variant="secondary" size="sm" onClick={() => setShowSolution((s) => !s)}>
                {showSolution ? "Hide Solution Notes" : "Reveal Solution Notes"}
              </Button>
              {showSolution && (
                <div className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)] p-3.5">
                  <AcademicMarkdown content={question.solution_notes} className="text-[13px]" />
                </div>
              )}
            </div>
          )}

          <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
            <Label>Rate this attempt</Label>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                size="sm"
                disabled={attemptMut.isPending}
                onClick={() => attemptMut.mutate("got_it")}
              >
                Got it
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={attemptMut.isPending}
                onClick={() => attemptMut.mutate("partial")}
              >
                Partial
              </Button>
              <Button
                variant="secondary"
                size="sm"
                className="text-[var(--status-error)] border-[var(--status-error)]/35"
                disabled={attemptMut.isPending}
                onClick={() => attemptMut.mutate("missed")}
              >
                Missed
              </Button>
              <Button variant="primary" size="sm" className="ml-auto" onClick={() => onSolveInChat(question)}>
                <MessageSquare className="h-3.5 w-3.5" /> Solve in AI Chat
              </Button>
            </div>
          </div>
        </div>
      )}
    </Drawer>
  );
}
