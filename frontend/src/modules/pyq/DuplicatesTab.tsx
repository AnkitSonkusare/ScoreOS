import { Link, useNavigate } from "react-router-dom";
import { ExternalLink, MessageSquare, Repeat2 } from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Primitives";
import type { PyqDuplicatePair } from "@/types/pyqIntelligence";

const DUP_BADGE: Record<string, { label: string; tone: "error" | "warning" | "teal" }> = {
  exact: { label: "Asked verbatim", tone: "error" },
  near_duplicate: { label: "Nearly identical", tone: "warning" },
  conceptual: { label: "Same concept repeated", tone: "teal" },
};

export function DuplicatesTab({
  duplicates,
  papersCount,
  subjectId,
}: {
  duplicates: PyqDuplicatePair[];
  papersCount: number;
  subjectId?: string;
}) {
  const navigate = useNavigate();

  const generateModelAnswer = (pair: PyqDuplicatePair) => {
    const qa = pair.question_a;
    const qb = pair.question_b;
    const targetMarks = Math.max(qa.marks || 0, qb.marks || 0);
    const marksClause =
      targetMarks > 0
        ? ` sized specifically for a ${targetMarks}-mark exam answer (include clear structure, key terms, equations/diagrams if applicable, and concise bullet points so I can earn full marks)`
        : " in clean, exam-ready structure with key terms and steps";
    const p = new URLSearchParams({ mode: "exam" });
    if (subjectId) p.set("subject", subjectId);
    p.set(
      "prompt",
      `Write a model exam answer${marksClause}. This question repeated across ${qa.paper_label} (${qa.question_number}${qa.sub_label || ""}) and ${qb.paper_label} (${qb.question_number}${qb.sub_label || ""}):\n\n${qa.question_text}`
    );
    navigate(`/chat?${p.toString()}`);
  };

  if (duplicates.length === 0) {
    return (
      <div className="surface-panel rounded-[var(--radius-md)] p-10 text-center space-y-2">
        <Repeat2 className="mx-auto h-6 w-6 text-[var(--text-tertiary)]" />
        <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
          No repeated questions detected yet
        </h4>
        <p className="mx-auto max-w-md text-[12.5px] text-[var(--text-secondary)]">
          {papersCount < 2
            ? "Upload a second paper to spot questions that keep coming back across exams. Your Study Plan already works with 1 paper."
            : "No questions repeated closely across different uploaded papers — check Study Plan → Examiner Warnings for topic-level twists."}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <p className="text-[12.5px] text-[var(--text-secondary)]">
        Questions worth locking down completely because examiners have already asked them more than once.
      </p>
      {duplicates.map((pair) => {
        const mb = DUP_BADGE[pair.match_type] || DUP_BADGE.conceptual;
        const qa = pair.question_a;
        const qb = pair.question_b;
        const summary = `Asked in 2 papers · ${qa.paper_label}${qa.marks ? ` (${qa.marks}M)` : ""} & ${qb.paper_label}${qb.marks ? ` (${qb.marks}M)` : ""}`;
        return (
          <div key={pair.id} className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={mb.tone}>{mb.label}</Badge>
                <span className="text-[12px] font-medium text-[var(--text-primary)]">
                  {summary}
                </span>
              </div>
              <Button variant="primary" size="sm" onClick={() => generateModelAnswer(pair)}>
                <MessageSquare className="h-3.5 w-3.5" /> Generate model answer
              </Button>
            </div>

            <div className="grid md:grid-cols-2 gap-3">
              {[qa, qb].map((q) => (
                <div
                  key={q.question_id}
                  className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 space-y-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10.5px] text-[var(--text-tertiary)]">
                    <span className="font-semibold text-[var(--text-primary)]">
                      {q.paper_label} · {q.question_number}
                      {q.sub_label || ""}
                      {q.marks !== null ? ` · ${q.marks}M` : ""}
                      {q.page_number ? ` · p.${q.page_number}` : ""}
                    </span>
                    {q.document_id && (
                      <Link
                        to={`/library?doc=${q.document_id}`}
                        className="inline-flex items-center gap-0.5 text-[var(--accent-primary)] hover:underline"
                      >
                        Source <ExternalLink className="h-2.5 w-2.5" />
                      </Link>
                    )}
                  </div>
                  <AcademicMarkdown content={q.question_text} className="text-[12.5px]" />
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}
