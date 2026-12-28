import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  FileText,
  Image as ImageIcon,
  Loader2,
  PenLine,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  Wand2,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { Modal } from "@/components/ui/Overlay";
import { Badge } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { DocumentListResponse, Subject, SubjectDetail } from "@/types/api";
import type {
  PyqAuditResponse,
  PyqDraftOut,
  PyqQuestionDraft,
  PyqQuestionType,
} from "@/types/pyq";

type ImportSource = "library" | "upload" | "text";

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

export function ImportPyqModal({
  open,
  onClose,
  defaultSubjectId,
  onSuccess,
}: {
  open: boolean;
  onClose: () => void;
  defaultSubjectId?: string;
  onSuccess?: () => void;
}) {
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);
  const setActiveTask = useAppStore((s) => s.setActiveTask);
  const patchActiveTask = useAppStore((s) => s.patchActiveTask);
  const setProcessModalOpen = useAppStore((s) => s.setProcessModalOpen);

  const [source, setSource] = useState<ImportSource>("library");
  const [subjectId, setSubjectId] = useState(defaultSubjectId || "");
  const [selectedDocId, setSelectedDocId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [rawText, setRawText] = useState("");
  const [titleHint, setTitleHint] = useState("");
  const [draft, setDraft] = useState<PyqDraftOut | null>(null);
  const [editingIdx, setEditingIdx] = useState<number | null>(null);

  useEffect(() => {
    if (open) {
      setSubjectId(defaultSubjectId || "");
      setDraft(null);
      setFile(null);
      setSelectedDocId("");
      setRawText("");
      setTitleHint("");
      setEditingIdx(null);
    }
  }, [open, defaultSubjectId]);

  const { data: subjects = [] } = useQuery({
    queryKey: ["subjects"],
    queryFn: () => api.get<Subject[]>("/subjects"),
    enabled: open,
  });

  useEffect(() => {
    if (open && !subjectId && subjects[0]) {
      setSubjectId(subjects[0].id);
    }
  }, [open, subjectId, subjects]);

  const { data: docsResp } = useQuery({
    queryKey: ["documents", "pyq-picker", subjectId],
    queryFn: () =>
      api.get<DocumentListResponse>(
        `/documents?limit=100${subjectId ? `&subject_id=${subjectId}` : ""}`
      ),
    enabled: open && source === "library",
  });

  const { data: subjDetail } = useQuery({
    queryKey: ["subject", subjectId],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${subjectId}`),
    enabled: open && !!subjectId,
  });

  const docs = (docsResp?.items || []).filter((d) => d.status === "completed");
  const units = subjDetail?.units || [];
  const allTopics = units.flatMap((u) => u.topics.map((t) => ({ ...t, unit_number: u.unit_number })));

  // Allow Ctrl+V screenshot paste anywhere while modal is open on source step
  useEffect(() => {
    if (!open || draft) return;
    const onPaste = (e: ClipboardEvent) => {
      const items = Array.from(e.clipboardData?.items || []);
      const imgItem = items.find((i) => i.type.startsWith("image/"));
      if (imgItem) {
        const blob = imgItem.getAsFile();
        if (blob) {
          setSource("upload");
          setFile(new File([blob], `pasted_pyq_${Date.now()}.png`, { type: blob.type || "image/png" }));
          pushToast({ title: "Screenshot pasted", description: "Ready to extract questions.", variant: "info" });
        }
      }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [open, draft, pushToast]);

  const previewMut = useMutation({
    mutationFn: () => {
      const jobId = `pyq-prev-${Date.now()}`;
      const selectedDoc = docs.find((d) => d.id === selectedDocId);
      setActiveTask({
        id: jobId,
        kind: "pyq",
        title: source === "library" ? "Importing PYQ from Library" : "Extracting PYQ paper",
        filename: selectedDoc?.original_filename || file?.name || titleHint || "PYQ paper",
        stageKey: "source",
        stageMessage:
          source === "library"
            ? "Reading parsed pages & auto-refining with AI…"
            : "Extracting questions, marks & checking for errors…",
        progress: 14,
        techMeta: {
          engine: source === "library" ? "Library reuse + Auto-AI Refine" : "Vision / Local parser",
        },
      });
      setProcessModalOpen(true);

      const fd = new FormData();
      fd.append("subject_id", subjectId);
      fd.append("auto_refine", "true");
      fd.append("job_id", jobId);
      if (titleHint.trim()) fd.append("title_hint", titleHint.trim());
      if (source === "library" && selectedDocId) fd.append("document_id", selectedDocId);
      else if (source === "upload" && file) fd.append("file", file);
      else fd.append("raw_text", rawText);
      return api.post<PyqDraftOut>("/pyq/import/preview", fd);
    },
    onSuccess: (res) => {
      setDraft(res);
      setEditingIdx(null);
      setProcessModalOpen(false);
      pushToast({
        title: `Extracted ${res.questions.length} question(s)`,
        description: res.auto_refined
          ? `Auto-refined & audited (${res.audit_issues?.length || 0} notice(s)).`
          : `Parser: ${res.parser_used}. Review before saving.`,
        variant: res.questions.length > 0 ? "success" : "warning",
      });
    },
    onError: (err: Error) => {
      patchActiveTask({ error: err.message, done: true, progress: 0 });
      pushToast({ title: "Could not parse PYQ paper", description: err.message, variant: "error" });
    },
  });

  const refineMut = useMutation({
    mutationFn: () => {
      if (!draft) return Promise.reject(new Error("No draft"));
      const jobId = `pyq-ref-${Date.now()}`;
      setActiveTask({
        id: jobId,
        kind: "pyq",
        title: "Refining PYQ paper with AI",
        filename: draft.document_name || draft.title,
        stageKey: "extract",
        stageMessage: "Structuring questions, preserving parent marks & formatting…",
        progress: 40,
        techMeta: { engine: "Active Chat LLM" },
      });
      setProcessModalOpen(true);
      return api.post<PyqDraftOut>("/pyq/import/refine", {
        subject_id: draft.subject_id,
        raw_text: draft.raw_text,
        exam_name: draft.exam_name || null,
        exam_year: draft.exam_year || null,
        job_id: jobId,
      });
    },
    onSuccess: (refined) => {
      setDraft((prev) => ({
        ...refined,
        document_id: prev?.document_id || null,
        document_name: prev?.document_name || null,
      }));
      setEditingIdx(null);
      setProcessModalOpen(false);
      queryClient.invalidateQueries({ queryKey: ["usage-stats"] });
      pushToast({
        title: `AI refined ${refined.questions.length} question(s)`,
        description: `${refined.audit_issues?.length || 0} audit notice(s) found.`,
        variant: "success",
      });
    },
    onError: (err: Error) => {
      patchActiveTask({ error: err.message, done: true, progress: 0 });
      pushToast({ title: "AI refine failed", description: err.message, variant: "error" });
    },
  });

  const auditMut = useMutation({
    mutationFn: (autoFix: boolean) => {
      if (!draft) return Promise.reject(new Error("No draft"));
      return api.post<PyqAuditResponse>("/pyq/import/audit", {
        subject_id: draft.subject_id,
        title: draft.title,
        exam_name: draft.exam_name || null,
        exam_year: draft.exam_year || null,
        total_marks: draft.total_marks || null,
        raw_text: draft.raw_text || "",
        auto_fix: autoFix,
        questions: draft.questions,
      });
    },
    onSuccess: (res, autoFix) => {
      setDraft((prev) => ({
        ...res.draft,
        document_id: prev?.document_id || null,
        document_name: prev?.document_name || null,
        parser_used: prev?.parser_used || res.draft.parser_used,
      }));
      setEditingIdx(null);
      if (autoFix) {
        pushToast({
          title: res.fixes_applied.length > 0 ? "Auto-fixed detected issues" : "No automatic fixes needed",
          description: res.fixes_applied.join(" · ") || "Everything looks clean.",
          variant: res.fixes_applied.length > 0 ? "success" : "info",
        });
      }
    },
    onError: (err: Error) => {
      pushToast({ title: "Audit failed", description: err.message, variant: "error" });
    },
  });

  const commitMut = useMutation({
    mutationFn: () => {
      if (!draft) return Promise.reject(new Error("No draft"));
      const jobId = `pyq-save-${Date.now()}`;
      setActiveTask({
        id: jobId,
        kind: "pyq",
        title: "Saving & indexing PYQ paper",
        filename: draft.title,
        stageKey: "embed",
        stageMessage: "Embedding locally & detecting cross-paper repeats…",
        progress: 55,
        techMeta: { engine: "FastEmbed + Cross-paper linkage" },
      });
      setProcessModalOpen(true);
      return api.post<{
        paper_id: string;
        questions_saved: number;
        embedded_count: number;
        clusters_found: number;
      }>("/pyq/import/commit", {
        subject_id: draft.subject_id,
        document_id: draft.document_id || null,
        title: draft.title.trim() || "PYQ Paper",
        exam_name: draft.exam_name || null,
        exam_year: draft.exam_year || null,
        total_marks: draft.total_marks || null,
        parser_used: draft.parser_used,
        job_id: jobId,
        questions: draft.questions.filter((q) => q.question_text.trim().length >= 3),
      });
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["pyq-papers"] });
      queryClient.invalidateQueries({ queryKey: ["pyq-questions"] });
      queryClient.invalidateQueries({ queryKey: ["pyq-analytics"] });
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      setProcessModalOpen(false);
      pushToast({
        title: `Saved ${res.questions_saved} PYQ question(s)`,
        description: `${res.embedded_count} embedded locally · ${res.clusters_found} cross-paper cluster(s) detected.`,
        variant: "success",
      });
      onSuccess?.();
      onClose();
    },
    onError: (err: Error) => {
      patchActiveTask({ error: err.message, done: true, progress: 0 });
      pushToast({ title: "Could not save paper", description: err.message, variant: "error" });
    },
  });

  const updateQuestion = (idx: number, patch: Partial<PyqQuestionDraft>) => {
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            questions: prev.questions.map((q, i) => (i === idx ? { ...q, ...patch } : q)),
          }
        : prev
    );
  };

  const canPreview =
    !!subjectId &&
    ((source === "library" && !!selectedDocId) ||
      (source === "upload" && !!file) ||
      (source === "text" && rawText.trim().length >= 10));

  const issues = draft?.audit_issues || [];
  const hasAutoFixable = issues.some((i) => i.auto_fixable);
  const extractedSum = Math.round(
    (draft?.questions.reduce((acc, q) => acc + (Number(q.marks) || 0), 0) || 0) * 10
  ) / 10;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={draft ? "Review & Audit Extracted PYQ Questions" : "Import PYQ Question Paper"}
      description={
        draft
          ? "Formatted preview with automatic marks, orphan sub-part & formatting audit. Click any question to edit."
          : "Library papers reuse parsed Markdown (0× Vision cost) and auto-refine with your AI model."
      }
      maxWidth="max-w-4xl"
      footer={
        draft ? (
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Button variant="ghost" onClick={() => setDraft(null)}>
                Back
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setProcessModalOpen(true)}
                className="text-[11.5px] text-[var(--accent-primary)]"
              >
                See what&apos;s happening →
              </Button>
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                disabled={auditMut.isPending}
                onClick={() => auditMut.mutate(hasAutoFixable)}
              >
                {auditMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Wand2 className="h-3.5 w-3.5 text-[var(--accent-secondary)]" />
                )}
                {hasAutoFixable ? "Auto-fix Issues" : "Re-audit"}
              </Button>
              <Button
                variant="secondary"
                disabled={refineMut.isPending || !draft.raw_text}
                onClick={() => refineMut.mutate()}
              >
                {refineMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
                )}
                Refine with AI
              </Button>
              <Button
                variant="primary"
                disabled={commitMut.isPending || draft.questions.length === 0}
                onClick={() => commitMut.mutate()}
              >
                {commitMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                Save Paper ({draft.questions.length})
              </Button>
            </div>
          </div>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={!canPreview || previewMut.isPending}
              onClick={() => previewMut.mutate()}
            >
              {previewMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Extract Questions
            </Button>
          </>
        )
      }
    >
      {!draft ? (
        <div className="space-y-4">
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label>Subject *</Label>
              <Select value={subjectId} onChange={(e) => setSubjectId(e.target.value)}>
                <option value="">Select subject…</option>
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Paper Title (optional)</Label>
              <Input
                value={titleHint}
                onChange={(e) => setTitleHint(e.target.value)}
                placeholder="e.g. End Sem 2024"
              />
            </div>
          </div>

          <div className="inline-flex rounded-[var(--radius-xs)] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5 text-[12px]">
            {(
              [
                { id: "library", label: "From Library (0× Vision)" },
                { id: "upload", label: "Upload / Ctrl+V Image" },
                { id: "text", label: "Paste Text" },
              ] as const
            ).map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setSource(t.id)}
                className={`rounded-[6px] px-3 py-1.5 font-medium cursor-pointer transition-colors ${
                  source === t.id
                    ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                    : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {source === "library" && (
            <div className="space-y-2">
              <Label>Choose an already-processed document (auto-refined if AI chat model is set)</Label>
              {docs.length === 0 ? (
                <p className="rounded-[12px] border border-dashed border-[var(--border-default)] p-4 text-[12px] text-[var(--text-tertiary)]">
                  No completed documents in this subject yet. Upload a file or paste text instead.
                </p>
              ) : (
                <div className="max-h-56 overflow-y-auto divide-y divide-[var(--border-subtle)] rounded-[12px] border border-[var(--border-subtle)] bg-[var(--surface-panel)]">
                  {docs.map((d) => (
                    <button
                      key={d.id}
                      type="button"
                      onClick={() => setSelectedDocId(d.id)}
                      className={`w-full flex items-center justify-between gap-3 px-3.5 py-2.5 text-left text-[12.5px] cursor-pointer transition-colors ${
                        selectedDocId === d.id
                          ? "bg-[var(--accent-primary-soft)] text-[var(--text-primary)]"
                          : "hover:bg-[var(--surface-hover)] text-[var(--text-secondary)]"
                      }`}
                    >
                      <span className="flex items-center gap-2 min-w-0">
                        <FileText className="h-4 w-4 shrink-0 text-[var(--accent-primary)]" />
                        <span className="truncate font-medium">{d.original_filename}</span>
                      </span>
                      <span className="font-mono text-[10.5px] text-[var(--text-tertiary)] shrink-0">
                        {d.page_count}p · {d.category}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {source === "upload" && (
            <label className="flex flex-col items-center justify-center gap-2 rounded-[14px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-canvas)] p-7 cursor-pointer hover:border-[var(--accent-primary)] transition-colors text-center">
              <input
                type="file"
                accept=".pdf,.docx,.pptx,.txt,.md,.png,.jpg,.jpeg,.webp"
                className="hidden"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
              {file ? (
                <>
                  <ImageIcon className="h-6 w-6 text-[var(--accent-primary)]" />
                  <p className="text-[13px] font-medium text-[var(--text-primary)]">{file.name}</p>
                  <p className="text-[11px] text-[var(--text-tertiary)]">Click to replace or press Ctrl+V</p>
                </>
              ) : (
                <>
                  <Upload className="h-6 w-6 text-[var(--text-tertiary)]" />
                  <p className="text-[13px] font-medium text-[var(--text-primary)]">
                    Drop a PDF / image, browse, or press Ctrl+V
                  </p>
                  <p className="text-[11px] text-[var(--text-tertiary)]">
                    PDF, DOCX, PPTX, TXT, MD, PNG, JPG, WEBP — saved once in Library under PYQ.
                  </p>
                </>
              )}
            </label>
          )}

          {source === "text" && (
            <div>
              <Label>Paste question paper text</Label>
              <Textarea
                rows={7}
                value={rawText}
                onChange={(e) => setRawText(e.target.value)}
                placeholder={"Section A\nQ1. Define the key concept and state its significance. [2 marks]\nQ2. Solve or explain with a worked example... [5 marks]"}
                className="font-mono text-[12px]"
              />
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid sm:grid-cols-4 gap-3">
            <div className="sm:col-span-2">
              <Label>Paper Title</Label>
              <Input
                value={draft.title}
                onChange={(e) => setDraft({ ...draft, title: e.target.value })}
              />
            </div>
            <div>
              <Label>Exam Year</Label>
              <Input
                type="number"
                value={draft.exam_year ?? ""}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    exam_year: e.target.value ? Number(e.target.value) : null,
                  })
                }
                placeholder="2025"
              />
            </div>
            <div>
              <Label>Total Marks</Label>
              <Input
                type="number"
                value={draft.total_marks ?? ""}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    total_marks: e.target.value ? Number(e.target.value) : null,
                  })
                }
                placeholder="50"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="accent">{draft.parser_used}</Badge>
              {draft.auto_refined && <Badge tone="success">Auto-refined</Badge>}
              <Badge tone="neutral">
                Sum: {extractedSum}M{draft.total_marks ? ` / ${draft.total_marks}M` : ""}
              </Badge>
              {draft.document_name && <span className="text-[var(--text-tertiary)] truncate max-w-[200px]">{draft.document_name}</span>}
            </div>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                const nextIdx = draft.questions.length;
                setDraft({
                  ...draft,
                  questions: [
                    ...draft.questions,
                    {
                      question_number: `Q${nextIdx + 1}`,
                      question_text: "",
                      marks: 5,
                      question_type: "short_answer",
                      difficulty: "medium",
                      cognitive_level: "understand",
                    },
                  ],
                });
                setEditingIdx(nextIdx);
              }}
            >
              <Plus className="h-3.5 w-3.5" /> Add Question
            </Button>
          </div>

          {/* Quality Audit Summary Panel */}
          {issues.length > 0 ? (
            <div className="rounded-[12px] border border-[var(--status-warning)]/35 bg-[var(--status-warning-soft)]/45 p-3 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <p className="flex items-center gap-1.5 text-[12px] font-semibold text-[var(--status-warning)]">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Audit found {issues.length} notice(s)
                </p>
                {hasAutoFixable && (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => auditMut.mutate(true)}
                    disabled={auditMut.isPending}
                  >
                    <Wand2 className="h-3 w-3" /> Auto-fix now
                  </Button>
                )}
              </div>
              <div className="space-y-1 max-h-28 overflow-y-auto">
                {issues.map((iss, idx) => (
                  <p key={idx} className="text-[11.5px] text-[var(--text-primary)] leading-snug">
                    <span className="font-mono text-[9.5px] uppercase mr-1.5 opacity-75">[{iss.severity}]</span>
                    <AcademicMarkdown inline content={iss.message} />
                  </p>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-[10px] border border-[var(--status-success)]/30 bg-[var(--status-success-soft)]/40 px-3 py-2 text-[12px] text-[var(--status-success)]">
              <CheckCircle2 className="h-3.5 w-3.5" />
              All extraction checks passed — marks, sub-parts, and formatting look clean!
            </div>
          )}

          {(draft.auto_fixes?.length || 0) > 0 && (
            <p className="text-[11px] text-[var(--status-success)]">
              Auto-fixes applied: {draft.auto_fixes!.join(" · ")}
            </p>
          )}

          {draft.warnings.length > 0 && (
            <div className="rounded-[10px] border border-[var(--status-warning)]/35 bg-[var(--status-warning-soft)]/40 px-3 py-2 text-[11.5px] text-[var(--status-warning)]">
              {draft.warnings.join(" · ")}
            </div>
          )}

          <div className="max-h-[40vh] overflow-y-auto space-y-2.5 pr-1">
            {draft.questions.map((q, idx) => {
              const isEditing = editingIdx === idx || !q.question_text.trim();
              return (
                <div
                  key={`${idx}-${q.question_number}`}
                  className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-2"
                >
                  <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 items-center">
                    <Input
                      value={q.question_number}
                      onChange={(e) => updateQuestion(idx, { question_number: e.target.value })}
                      placeholder="Q1"
                      className="h-8 text-[12px]"
                    />
                    <Input
                      value={q.sub_label || ""}
                      onChange={(e) => updateQuestion(idx, { sub_label: e.target.value || null })}
                      placeholder="(a)"
                      className="h-8 text-[12px]"
                    />
                    <Input
                      type="number"
                      value={q.marks ?? ""}
                      onChange={(e) =>
                        updateQuestion(idx, { marks: e.target.value === "" ? null : Number(e.target.value) })
                      }
                      placeholder="Marks"
                      className="h-8 text-[12px]"
                    />
                    <Select
                      value={q.question_type}
                      onChange={(e) => updateQuestion(idx, { question_type: e.target.value as PyqQuestionType })}
                      className="h-8 text-[11.5px]"
                    >
                      {QUESTION_TYPES.map((t) => (
                        <option key={t.value} value={t.value}>
                          {t.label}
                        </option>
                      ))}
                    </Select>
                    <Select
                      value={q.unit_id || ""}
                      onChange={(e) => updateQuestion(idx, { unit_id: e.target.value || null, topic_id: null })}
                      className="h-8 text-[11.5px]"
                    >
                      <option value="">Unit…</option>
                      {units.map((u) => (
                        <option key={u.id} value={u.id}>
                          U{u.unit_number}: {u.title}
                        </option>
                      ))}
                    </Select>
                    <div className="flex items-center justify-end gap-1">
                      <Select
                        value={q.topic_id || ""}
                        onChange={(e) => updateQuestion(idx, { topic_id: e.target.value || null })}
                        className="h-8 flex-1 text-[11.5px]"
                      >
                        <option value="">Topic…</option>
                        {allTopics
                          .filter((t) => !q.unit_id || t.unit_id === q.unit_id)
                          .map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.title}
                            </option>
                          ))}
                      </Select>
                      <button
                        type="button"
                        title={isEditing ? "Formatted preview" : "Edit wording"}
                        onClick={() => setEditingIdx(isEditing ? null : idx)}
                        className="p-1.5 text-[var(--text-tertiary)] hover:text-[var(--accent-primary)] cursor-pointer"
                      >
                        {isEditing ? <Eye className="h-3.5 w-3.5" /> : <PenLine className="h-3.5 w-3.5" />}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setDraft({ ...draft, questions: draft.questions.filter((_, i) => i !== idx) })
                        }
                        className="p-1.5 text-[var(--text-tertiary)] hover:text-[var(--status-error)] cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                  {isEditing ? (
                    <Textarea
                      rows={3}
                      value={q.question_text}
                      onChange={(e) => updateQuestion(idx, { question_text: e.target.value })}
                      placeholder="Question wording (LaTeX $...$ preserved)…"
                      className="text-[12.5px] font-mono"
                    />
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
        </div>
      )}
    </Modal>
  );
}
