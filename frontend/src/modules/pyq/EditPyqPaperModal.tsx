import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, Loader2, PenLine, Plus, Trash2 } from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { Modal } from "@/components/ui/Overlay";
import { Badge } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { SubjectDetail } from "@/types/api";
import type {
  PyqCognitive,
  PyqDifficulty,
  PyqPaperItem,
  PyqQuestionDraft,
  PyqQuestionItem,
  PyqQuestionType,
} from "@/types/pyq";

const QUESTION_TYPES: { value: PyqQuestionType; label: string }[] = [
  { value: "short_answer", label: "Short Answer" },
  { value: "long_answer", label: "Long Answer" },
  { value: "numerical", label: "Numerical" },
  { value: "derivation", label: "Derivation" },
  { value: "definition", label: "Definition" },
  { value: "mcq", label: "MCQ" },
  { value: "comparison", label: "Comparison" },
  { value: "diagram", label: "Diagram" },
  { value: "case_based", label: "Case-Based" },
  { value: "programming", label: "Programming" },
  { value: "explanation", label: "Explanation" },
];

export function EditPyqPaperModal({
  paper,
  open,
  onClose,
  onSaved,
}: {
  paper: PyqPaperItem | null;
  open: boolean;
  onClose: () => void;
  onSaved?: () => void;
}) {
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);

  const [title, setTitle] = useState("");
  const [examName, setExamName] = useState("");
  const [examYear, setExamYear] = useState("");
  const [semesterLabel, setSemesterLabel] = useState("");
  const [totalMarks, setTotalMarks] = useState("");
  const [durationMinutes, setDurationMinutes] = useState("");
  const [instructions, setInstructions] = useState("");
  const [questions, setQuestions] = useState<PyqQuestionDraft[]>([]);
  const [editingIdx, setEditingIdx] = useState<number | null>(null);
  const [initializedFor, setInitializedFor] = useState<string | null>(null);

  const { data: paperQuestions, isFetching: loadingQs } = useQuery({
    queryKey: ["pyq-questions-edit", paper?.id],
    queryFn: () => api.get<PyqQuestionItem[]>(`/pyq/questions?paper_id=${paper!.id}`),
    enabled: open && !!paper?.id,
  });

  const { data: subjDetail } = useQuery({
    queryKey: ["subject", paper?.subject_id],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${paper!.subject_id}`),
    enabled: open && !!paper?.subject_id,
  });

  useEffect(() => {
    if (!open || !paper) {
      setInitializedFor(null);
      return;
    }
    if (initializedFor === paper.id) return;
    setTitle(paper.title || "");
    setExamName(paper.exam_name || "");
    setExamYear(paper.exam_year != null ? String(paper.exam_year) : "");
    setSemesterLabel(paper.semester_label || "");
    setTotalMarks(paper.total_marks != null ? String(paper.total_marks) : "");
    setDurationMinutes(paper.duration_minutes != null ? String(paper.duration_minutes) : "");
    setInstructions(paper.instructions || "");
    if (paperQuestions) {
      const sorted = [...paperQuestions].sort((a, b) => {
        const na = parseInt(a.question_number.replace(/\D/g, ""), 10) || 0;
        const nb = parseInt(b.question_number.replace(/\D/g, ""), 10) || 0;
        if (na !== nb) return na - nb;
        return (a.sub_label || "").localeCompare(b.sub_label || "");
      });
      setQuestions(
        sorted.map((q) => ({
          question_number: q.question_number,
          sub_label: q.sub_label,
          section: q.section,
          page_number: q.page_number,
          question_text: q.question_text,
          marks: q.marks,
          question_type: q.question_type,
          difficulty: q.difficulty,
          cognitive_level: q.cognitive_level,
          unit_id: q.unit_id,
          topic_id: q.topic_id,
          solution_notes: q.solution_notes,
        }))
      );
      setEditingIdx(null);
      setInitializedFor(paper.id);
    }
  }, [open, paper, paperQuestions, initializedFor]);

  const units = subjDetail?.units || [];
  const allTopics = units.flatMap((u) => u.topics.map((t) => ({ ...t, unit_number: u.unit_number })));

  const updateQ = (idx: number, patch: Partial<PyqQuestionDraft>) => {
    setQuestions((prev) => prev.map((q, i) => (i === idx ? { ...q, ...patch } : q)));
  };

  const saveMut = useMutation({
    mutationFn: () => {
      if (!paper) return Promise.reject(new Error("No paper selected"));
      const validQs = questions.filter((q) => q.question_text.trim().length >= 3);
      if (validQs.length === 0) {
        return Promise.reject(new Error("Keep at least one question before saving."));
      }
      return api.post<{
        paper_id: string;
        questions_saved: number;
        clusters_found: number;
      }>("/pyq/import/commit", {
        subject_id: paper.subject_id,
        document_id: paper.document_id || null,
        target_paper_id: paper.id,
        title: title.trim() || paper.title,
        exam_name: examName.trim() || null,
        exam_year: examYear.trim() ? Number(examYear) : null,
        semester_label: semesterLabel.trim() || null,
        total_marks: totalMarks.trim() ? Number(totalMarks) : null,
        duration_minutes: durationMinutes.trim() ? Number(durationMinutes) : null,
        instructions: instructions.trim() || null,
        parser_used: paper.parser_used,
        questions: validQs,
      });
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["pyq-papers"] });
      queryClient.invalidateQueries({ queryKey: ["pyq-questions"] });
      queryClient.invalidateQueries({ queryKey: ["pyq-questions-edit", paper?.id] });
      queryClient.invalidateQueries({ queryKey: ["pyq-analytics"] });
      pushToast({
        title: "Paper updated",
        description: `Saved ${res.questions_saved} question(s) in place — practice history and flags preserved.`,
        variant: "success",
      });
      onSaved?.();
      onClose();
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not save changes", description: err.message, variant: "error" });
    },
  });

  const marksSum =
    Math.round(questions.reduce((acc, q) => acc + (Number(q.marks) || 0), 0) * 10) / 10;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Edit PYQ Paper"
      description="Manually edit paper details and every question. Saves in place without losing your practice attempts or revision flags."
      maxWidth="max-w-5xl"
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[12px]">
            <Badge tone="neutral">
              {questions.length} question{questions.length === 1 ? "" : "s"}
            </Badge>
            <Badge
              tone={
                totalMarks.trim() && marksSum > Number(totalMarks) * 2.05
                  ? "error"
                  : "accent"
              }
            >
              Sum: {marksSum}M{totalMarks.trim() ? ` / ${totalMarks}M` : ""}
            </Badge>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={saveMut.isPending || loadingQs || questions.length === 0}
              onClick={() => saveMut.mutate()}
            >
              {saveMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Save Changes
            </Button>
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        {/* Paper metadata */}
        <div className="grid sm:grid-cols-6 gap-3">
          <div className="sm:col-span-3">
            <Label>Paper Title</Label>
            <Input value={title} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div>
            <Label>Exam Type</Label>
            <Input
              value={examName}
              onChange={(e) => setExamName(e.target.value)}
              placeholder="Mid Sem / End Sem"
            />
          </div>
          <div>
            <Label>Year</Label>
            <Input
              type="number"
              value={examYear}
              onChange={(e) => setExamYear(e.target.value)}
              placeholder="2025"
            />
          </div>
          <div>
            <Label>Total Marks</Label>
            <Input
              type="number"
              value={totalMarks}
              onChange={(e) => setTotalMarks(e.target.value)}
              placeholder="50"
            />
          </div>
        </div>

        <div className="grid sm:grid-cols-6 gap-3">
          <div className="sm:col-span-2">
            <Label>Semester (optional)</Label>
            <Input
              value={semesterLabel}
              onChange={(e) => setSemesterLabel(e.target.value)}
              placeholder="e.g. Sem 1"
            />
          </div>
          <div>
            <Label>Duration (min)</Label>
            <Input
              type="number"
              value={durationMinutes}
              onChange={(e) => setDurationMinutes(e.target.value)}
              placeholder="180"
            />
          </div>
          <div className="sm:col-span-3">
            <Label>Instructions (optional)</Label>
            <Input
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="e.g. Solve any three from each section"
            />
          </div>
        </div>

        {/* Questions Header */}
        <div className="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)]">
          <p className="text-[12.5px] font-semibold text-[var(--text-primary)]">
            Questions ({questions.length}) — click any question card to edit wording or solution notes
          </p>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              const nextIdx = questions.length;
              setQuestions((prev) => [
                ...prev,
                {
                  question_number: `Q${nextIdx + 1}`,
                  sub_label: null,
                  section: null,
                  page_number: null,
                  question_text: "",
                  marks: 5,
                  question_type: "short_answer",
                  difficulty: "medium",
                  cognitive_level: "understand",
                  unit_id: null,
                  topic_id: null,
                  solution_notes: null,
                },
              ]);
              setEditingIdx(nextIdx);
            }}
          >
            <Plus className="h-3.5 w-3.5" /> Add Question
          </Button>
        </div>

        {loadingQs && initializedFor !== paper?.id ? (
          <div className="flex items-center justify-center py-12 text-[13px] text-[var(--text-tertiary)] gap-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading paper questions…
          </div>
        ) : (
          <div className="max-h-[46vh] overflow-y-auto space-y-2.5 pr-1">
            {questions.map((q, idx) => {
              const isEditing = editingIdx === idx || !q.question_text.trim();
              return (
                <div
                  key={`${idx}-${q.question_number}-${q.sub_label || ""}`}
                  className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-2.5"
                >
                  {/* Top row: numbering, section, page, marks, type, actions */}
                  <div className="grid grid-cols-2 sm:grid-cols-8 gap-2 items-center">
                    <Input
                      value={q.question_number}
                      onChange={(e) => updateQ(idx, { question_number: e.target.value })}
                      placeholder="Q1"
                      aria-label="Question number"
                      className="h-8 text-[12px]"
                    />
                    <Input
                      value={q.sub_label || ""}
                      onChange={(e) => updateQ(idx, { sub_label: e.target.value || null })}
                      placeholder="(a)"
                      aria-label="Sub-part"
                      className="h-8 text-[12px]"
                    />
                    <Input
                      value={q.section || ""}
                      onChange={(e) => updateQ(idx, { section: e.target.value || null })}
                      placeholder="Sec"
                      aria-label="Section"
                      className="h-8 text-[12px]"
                    />
                    <Input
                      type="number"
                      value={q.page_number ?? ""}
                      onChange={(e) =>
                        updateQ(idx, {
                          page_number: e.target.value === "" ? null : Number(e.target.value),
                        })
                      }
                      placeholder="Pg"
                      aria-label="Page number"
                      className="h-8 text-[12px]"
                    />
                    <Input
                      type="number"
                      value={q.marks ?? ""}
                      onChange={(e) =>
                        updateQ(idx, {
                          marks: e.target.value === "" ? null : Number(e.target.value),
                        })
                      }
                      placeholder="Marks"
                      aria-label="Marks"
                      className="h-8 text-[12px]"
                    />
                    <Select
                      value={q.question_type}
                      onChange={(e) =>
                        updateQ(idx, { question_type: e.target.value as PyqQuestionType })
                      }
                      className="h-8 text-[11.5px] sm:col-span-2"
                    >
                      {QUESTION_TYPES.map((t) => (
                        <option key={t.value} value={t.value}>
                          {t.label}
                        </option>
                      ))}
                    </Select>
                    <div className="flex items-center justify-end gap-1">
                      <button
                        type="button"
                        title={isEditing ? "Formatted preview" : "Edit question"}
                        onClick={() => setEditingIdx(isEditing ? null : idx)}
                        className="p-1.5 rounded text-[var(--text-tertiary)] hover:text-[var(--accent-primary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                      >
                        {isEditing ? <Eye className="h-3.5 w-3.5" /> : <PenLine className="h-3.5 w-3.5" />}
                      </button>
                      <button
                        type="button"
                        title="Remove question"
                        onClick={() => {
                          setQuestions((prev) => prev.filter((_, i) => i !== idx));
                          if (editingIdx === idx) setEditingIdx(null);
                        }}
                        className="p-1.5 rounded text-[var(--text-tertiary)] hover:text-[var(--status-error)] hover:bg-[var(--status-error-soft)] cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {/* Second row: difficulty, cognitive, unit, topic */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    <Select
                      value={q.difficulty}
                      onChange={(e) =>
                        updateQ(idx, { difficulty: e.target.value as PyqDifficulty })
                      }
                      className="h-8 text-[11.5px]"
                    >
                      <option value="easy">Easy</option>
                      <option value="medium">Medium</option>
                      <option value="hard">Hard</option>
                    </Select>
                    <Select
                      value={q.cognitive_level}
                      onChange={(e) =>
                        updateQ(idx, { cognitive_level: e.target.value as PyqCognitive })
                      }
                      className="h-8 text-[11.5px]"
                    >
                      <option value="remember">Remember</option>
                      <option value="understand">Understand</option>
                      <option value="apply">Apply</option>
                      <option value="analyze">Analyze</option>
                    </Select>
                    <Select
                      value={q.unit_id || ""}
                      onChange={(e) =>
                        updateQ(idx, { unit_id: e.target.value || null, topic_id: null })
                      }
                      className="h-8 text-[11.5px]"
                    >
                      <option value="">No unit</option>
                      {units.map((u) => (
                        <option key={u.id} value={u.id}>
                          U{u.unit_number}: {u.title}
                        </option>
                      ))}
                    </Select>
                    <Select
                      value={q.topic_id || ""}
                      onChange={(e) => updateQ(idx, { topic_id: e.target.value || null })}
                      className="h-8 text-[11.5px]"
                    >
                      <option value="">No topic</option>
                      {allTopics
                        .filter((t) => !q.unit_id || t.unit_id === q.unit_id)
                        .map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.title}
                          </option>
                        ))}
                    </Select>
                  </div>

                  {/* Body + Solution Notes */}
                  {isEditing ? (
                    <div className="space-y-2">
                      <div>
                        <Label className="text-[10.5px]">Question Text (Markdown / LaTeX `$...$`)</Label>
                        <Textarea
                          rows={4}
                          value={q.question_text}
                          onChange={(e) => updateQ(idx, { question_text: e.target.value })}
                          className="font-mono text-[12px]"
                        />
                      </div>
                      <div>
                        <Label className="text-[10.5px]">Solution Notes (optional)</Label>
                        <Textarea
                          rows={2}
                          value={q.solution_notes || ""}
                          onChange={(e) =>
                            updateQ(idx, { solution_notes: e.target.value || null })
                          }
                          placeholder="Key steps, hints, or final answer…"
                          className="text-[12px]"
                        />
                      </div>
                    </div>
                  ) : (
                    <div
                      onClick={() => setEditingIdx(idx)}
                      className="rounded-[9px] border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-3 py-2 cursor-text hover:border-[var(--accent-primary)]/45 transition-colors"
                    >
                      <AcademicMarkdown content={q.question_text} className="text-[12.5px]" />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </Modal>
  );
}
