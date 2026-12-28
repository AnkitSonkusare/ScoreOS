import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  Flag,
  FileImage,
  Loader2,
  PenLine,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { Badge } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { PyqPaperItem } from "@/types/pyq";
import type { PyqPaperVerification, PyqReviewQueueItem, ReviewStatus } from "@/types/pyqIntelligence";

function confidenceTone(score: number): "success" | "warning" | "error" {
  if (score >= 0.8) return "success";
  if (score >= 0.6) return "warning";
  return "error";
}

export function ReviewQueueTab({
  subjectId,
  papers,
  defaultStatus = "issues_only",
  focusQuestionId,
  hasPaperIssues = false,
  onChanged,
}: {
  subjectId?: string;
  papers: PyqPaperItem[];
  defaultStatus?: string;
  focusQuestionId?: string | null;
  hasPaperIssues?: boolean;
  onChanged: () => void;
}) {
  const pushToast = useAppStore((s) => s.pushToast);
  const [paperFilter, setPaperFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>(defaultStatus);
  const [activeIdx, setActiveIdx] = useState(0);
  const [previewMode, setPreviewMode] = useState<"edit" | "render">("edit");
  const [imgFailed, setImgFailed] = useState(false);

  const params = new URLSearchParams({ status: statusFilter });
  if (subjectId) params.set("subject_id", subjectId);
  if (paperFilter) params.set("paper_id", paperFilter);

  const { data: items = [], isLoading, refetch } = useQuery({
    queryKey: ["pyq-review-queue", params.toString()],
    queryFn: () => api.get<PyqReviewQueueItem[]>(`/pyq/review-queue?${params.toString()}`),
  });

  useEffect(() => {
    if (!focusQuestionId) return;
    const found = items.findIndex((i) => i.id === focusQuestionId);
    if (found >= 0) {
      setActiveIdx(found);
    } else if (statusFilter !== "all") {
      setStatusFilter("all");
    }
  }, [focusQuestionId, items, statusFilter]);

  const current = items[Math.min(activeIdx, Math.max(0, items.length - 1))] || null;

  const [qText, setQText] = useState("");
  const [qNum, setQNum] = useState("");
  const [subLabel, setSubLabel] = useState("");
  const [pageNum, setPageNum] = useState("");
  const [marks, setMarks] = useState("");
  const [qType, setQType] = useState("short_answer");
  const [diff, setDiff] = useState("medium");
  const [cog, setCog] = useState("understand");

  useEffect(() => {
    setImgFailed(false);
    if (!current) return;
    setQText(current.question_text);
    setQNum(current.question_number);
    setSubLabel(current.sub_label || "");
    setPageNum(current.page_number !== null ? String(current.page_number) : "");
    setMarks(current.marks !== null ? String(current.marks) : "");
    setQType(current.question_type);
    setDiff(current.difficulty);
    setCog(current.cognitive_level);
  }, [current?.id]);

  const reviewMut = useMutation({
    mutationFn: ({ id, status }: { id: string; status: ReviewStatus }) =>
      api.patch(`/pyq/review/${id}`, {
        review_status: status,
        question_text: qText.trim(),
        question_number: qNum.trim() || "Q1",
        sub_label: subLabel.trim() || null,
        page_number: pageNum.trim() ? Number(pageNum) : null,
        marks: marks.trim() !== "" ? Number(marks) : null,
        question_type: qType,
        difficulty: diff,
        cognitive_level: cog,
      }),
    onSuccess: (_, vars) => {
      pushToast({
        title:
          vars.status === "verified"
            ? "Verified"
            : vars.status === "flagged"
            ? "Flagged for follow-up"
            : "Rejected from analytics",
        variant: vars.status === "verified" ? "success" : "info",
      });
      refetch();
      onChanged();
    },
    onError: (err: Error) => {
      pushToast({ title: "Review save failed", description: err.message, variant: "error" });
    },
  });

  const verifyPaperMut = useMutation({
    mutationFn: (pid: string) => api.post<PyqPaperVerification>(`/pyq/papers/${pid}/verify`),
    onSuccess: (res) => {
      pushToast({
        title: `Verified paper: ${res.paper_label}`,
        description: `${res.verified_questions} question(s) verified · completeness ${res.completeness_score}%.`,
        variant: "success",
      });
      refetch();
      onChanged();
    },
  });

  const fullPreviewUrl = current?.preview_url || null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setActiveIdx(0); }} className="h-8 w-[160px]">
            <option value="issues_only">Issues only</option>
            <option value="needs_review">Needs review</option>
            <option value="flagged">Flagged</option>
            <option value="verified">Verified</option>
            <option value="rejected">Rejected</option>
            <option value="all">All questions</option>
          </Select>
          <Select value={paperFilter} onChange={(e) => { setPaperFilter(e.target.value); setActiveIdx(0); }} className="h-8 w-[200px]">
            <option value="">All papers</option>
            {papers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.paper_label || p.title}
              </option>
            ))}
          </Select>
          <span className="font-mono text-[11px] text-[var(--text-tertiary)]">
            {items.length} item(s)
          </span>
        </div>

        {(paperFilter || current?.paper_id) && (
          <Button
            variant="secondary"
            size="sm"
            disabled={verifyPaperMut.isPending}
            onClick={() => verifyPaperMut.mutate(paperFilter || current!.paper_id)}
          >
            <ShieldCheck className="h-3.5 w-3.5 text-[var(--status-success)]" />
            Verify Entire Paper
          </Button>
        )}
      </div>

      {isLoading ? (
        <div className="surface-panel rounded-[var(--radius-md)] p-8 text-center text-[var(--text-tertiary)]">
          <Loader2 className="mx-auto h-5 w-5 animate-spin" />
        </div>
      ) : !current ? (
        <div className="surface-panel rounded-[var(--radius-md)] p-10 text-center space-y-2">
          <CheckCircle2 className="mx-auto h-7 w-7 text-[var(--status-success)]" />
          <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
            {statusFilter === "issues_only" ? "No question-level issues" : "Queue is clear!"}
          </h4>
          <p className="text-[12.5px] text-[var(--text-secondary)]">
            {statusFilter === "issues_only" && hasPaperIssues
              ? "All individual questions look clean. Resolve the paper-level issue(s) listed above."
              : `No questions match "${statusFilter.replace("_", " ")}". Switch to All questions anytime to inspect extractions side-by-side.`}
          </p>
        </div>
      ) : (
        <div className="grid lg:grid-cols-12 gap-4">
          {/* Queue Rail */}
          <div className="lg:col-span-3 surface-panel rounded-[var(--radius-md)] p-2 space-y-1 max-h-[600px] overflow-y-auto">
            {items.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveIdx(idx)}
                className={`w-full rounded-[8px] px-2.5 py-2 text-left text-[11.5px] cursor-pointer transition-colors ${
                  item.id === current.id
                    ? "bg-[var(--accent-primary-soft)] text-[var(--text-primary)] border border-[var(--accent-primary)]/35"
                    : "hover:bg-[var(--surface-hover)] text-[var(--text-secondary)]"
                }`}
              >
                <div className="flex items-center justify-between gap-1 font-mono text-[10px]">
                  <span className="font-semibold truncate">
                    {item.question_number}{item.sub_label || ""} · {item.marks !== null ? `${item.marks}M` : "?M"}
                  </span>
                  <Badge tone={confidenceTone(item.extraction_confidence)}>
                    {Math.round(item.extraction_confidence * 100)}%
                  </Badge>
                </div>
                <div className="mt-0.5 line-clamp-1 text-[11px] overflow-hidden">
                  <AcademicMarkdown inline content={item.question_text.replace(/\s+/g, " ")} />
                </div>
              </button>
            ))}
          </div>

          {/* Side-by-Side Source + Editor */}
          <div className="lg:col-span-9 grid md:grid-cols-2 gap-4">
            {/* Source Page Preview */}
            <div className="surface-panel rounded-[var(--radius-md)] p-3.5 space-y-2.5 flex flex-col">
              <div className="flex items-center justify-between gap-2 text-[11.5px]">
                <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
                  <FileImage className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
                  {current.paper_label}
                  {current.page_number ? ` · Page ${current.page_number}` : ""}
                </span>
                <Badge tone={confidenceTone(current.extraction_confidence)}>
                  Confidence {Math.round(current.extraction_confidence * 100)}%
                </Badge>
              </div>
              {fullPreviewUrl && !imgFailed ? (
                <div className="overflow-auto rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] max-h-[500px]">
                  <img
                    src={fullPreviewUrl}
                    alt={`Source page ${current.page_number}`}
                    onError={() => setImgFailed(true)}
                    className="w-full h-auto object-contain"
                  />
                </div>
              ) : (
                <div className="flex-1 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 overflow-auto max-h-[460px]">
                  <p className="font-mono text-[10px] uppercase text-[var(--text-tertiary)] mb-1.5">
                    Extracted Page Excerpt
                  </p>
                  <AcademicMarkdown
                    content={current.raw_excerpt || current.question_text}
                    className="text-[12px]"
                  />
                </div>
              )}
            </div>

            {/* Editable Extraction Fields */}
            <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
              {current.field_warnings.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {current.field_warnings.map((w) => (
                    <Badge key={w} tone="warning">
                      <AlertTriangle className="h-3 w-3 mr-0.5 inline" />
                      {w.replace(/_/g, " ")}
                    </Badge>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-4 gap-2">
                <div>
                  <Label>Q #</Label>
                  <Input value={qNum} onChange={(e) => setQNum(e.target.value)} className="h-8 text-[12px]" />
                </div>
                <div>
                  <Label>Sub</Label>
                  <Input value={subLabel} onChange={(e) => setSubLabel(e.target.value)} placeholder="(a)" className="h-8 text-[12px]" />
                </div>
                <div>
                  <Label>Marks</Label>
                  <Input type="number" step={0.5} value={marks} onChange={(e) => setMarks(e.target.value)} className="h-8 text-[12px]" />
                </div>
                <div>
                  <Label>Page</Label>
                  <Input type="number" value={pageNum} onChange={(e) => setPageNum(e.target.value)} className="h-8 text-[12px]" />
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <Label>Question Text (Markdown + LaTeX)</Label>
                  <div className="inline-flex rounded-[6px] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5 text-[10.5px]">
                    <button
                      type="button"
                      onClick={() => setPreviewMode("edit")}
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 cursor-pointer ${
                        previewMode === "edit" ? "bg-[var(--surface-elevated)] font-medium" : "text-[var(--text-tertiary)]"
                      }`}
                    >
                      <PenLine className="h-2.5 w-2.5" /> Edit
                    </button>
                    <button
                      type="button"
                      onClick={() => setPreviewMode("render")}
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 cursor-pointer ${
                        previewMode === "render" ? "bg-[var(--surface-elevated)] font-medium" : "text-[var(--text-tertiary)]"
                      }`}
                    >
                      <Eye className="h-2.5 w-2.5" /> Preview
                    </button>
                  </div>
                </div>
                {previewMode === "edit" ? (
                  <Textarea rows={6} value={qText} onChange={(e) => setQText(e.target.value)} className="text-[12.5px] font-mono" />
                ) : (
                  <div className="min-h-[140px] rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                    <AcademicMarkdown content={qText} className="text-[13px]" />
                  </div>
                )}
              </div>

              <div className="grid grid-cols-3 gap-2">
                <div>
                  <Label>Type</Label>
                  <Select value={qType} onChange={(e) => setQType(e.target.value)} className="h-8 text-[12px]">
                    <option value="definition">Definition</option>
                    <option value="short_answer">Short Answer</option>
                    <option value="long_answer">Long Answer</option>
                    <option value="explanation">Explanation</option>
                    <option value="numerical">Numerical</option>
                    <option value="derivation">Derivation</option>
                    <option value="comparison">Comparison</option>
                    <option value="diagram">Diagram</option>
                    <option value="mcq">MCQ</option>
                    <option value="case_based">Case Based</option>
                    <option value="programming">Programming</option>
                  </Select>
                </div>
                <div>
                  <Label>Difficulty</Label>
                  <Select value={diff} onChange={(e) => setDiff(e.target.value)} className="h-8 text-[12px]">
                    <option value="easy">Easy</option>
                    <option value="medium">Medium</option>
                    <option value="hard">Hard</option>
                  </Select>
                </div>
                <div>
                  <Label>Cognitive</Label>
                  <Select value={cog} onChange={(e) => setCog(e.target.value)} className="h-8 text-[12px]">
                    <option value="remember">Remember</option>
                    <option value="understand">Understand</option>
                    <option value="apply">Apply</option>
                    <option value="analyze">Analyze</option>
                  </Select>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-[var(--border-subtle)]">
                <Button
                  variant="primary"
                  size="sm"
                  disabled={reviewMut.isPending}
                  onClick={() => reviewMut.mutate({ id: current.id, status: "verified" })}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" /> Verify &amp; Next
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={reviewMut.isPending}
                  onClick={() => reviewMut.mutate({ id: current.id, status: "flagged" })}
                >
                  <Flag className="h-3.5 w-3.5 text-[var(--status-warning)]" /> Flag
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={reviewMut.isPending}
                  onClick={() => reviewMut.mutate({ id: current.id, status: "rejected" })}
                  className="text-[var(--status-error)] ml-auto"
                >
                  <XCircle className="h-3.5 w-3.5" /> Reject
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
